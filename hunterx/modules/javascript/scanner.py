from __future__ import annotations

import base64
import json
from concurrent.futures import ThreadPoolExecutor
from urllib.parse import urljoin
from urllib.parse import urlsplit

from bs4 import BeautifulSoup

from hunterx.core.context import ScanContext
from hunterx.modules.javascript import common
from hunterx.modules.javascript import regex
from hunterx.modules.javascript.downloader import JavaScriptDownloader
from hunterx.modules.javascript.downloader import in_scope
from hunterx.modules.javascript.extractors import EndpointExtractor
from hunterx.modules.javascript.extractors import SecretExtractor
from hunterx.modules.javascript.extractors import URLExtractor
from hunterx.modules.javascript.models import JavaScriptResult


def _is_js(url: str) -> bool:

    try:
        return urlsplit(url).path.lower().endswith(common.DEFAULT_EXTENSIONS)
    except ValueError:
        return False


class JavaScriptScanner:

    def __init__(self) -> None:

        self.downloader = JavaScriptDownloader()
        self.secrets = SecretExtractor()
        self.endpoints = EndpointExtractor()
        self.urls = URLExtractor()

    def scan(self, context: ScanContext) -> JavaScriptResult:

        crawled = list(context.result.crawler.urls)
        root = f"https://{context.target}"

        queue = {u for u in crawled if _is_js(u) and in_scope(context, u)}

        pages = [root] + [
            u for u in crawled
            if not regex.STATIC.search(u) and in_scope(context, u)
        ]

        found = {"files": set(), "endpoints": set(), "calls": set(),
                 "urls": set(), "domains": set(), "maps": set()}
        findings: dict[tuple[str, str], dict] = {}

        workers = min(context.config.scanner.workers, common.MAX_WORKERS)

        with ThreadPoolExecutor(max_workers=workers) as executor:

            # HTML pages: inline scripts and <script src>
            for data in executor.map(
                lambda u: self._page(context, u),
                list(dict.fromkeys(pages))[: common.MAX_PAGES],
            ):
                queue |= data["next"]
                self._merge(found, findings, data)

            done: set[str] = set()

            # JavaScript files, following references to other chunks
            while queue and len(done) < common.MAX_FILES:

                batch = sorted(queue - done)[: common.MAX_FILES - len(done)]
                done.update(batch)
                queue = set()

                for data in executor.map(
                    lambda u: self._script(context, u), batch
                ):
                    queue |= data["next"]
                    self._merge(found, findings, data)

                queue -= done

        ordered = sorted(
            findings.values(),
            key=lambda f: (common.SEVERITIES.index(f["severity"]), f["type"], f["value"]),
        )

        # "METHOD /path" entries replace the bare path
        called = {c.split(" ", 1)[1] for c in found["calls"]}
        endpoints = sorted(
            found["calls"] | (found["endpoints"] - called),
            key=lambda e: (not regex.INTERESTING.search(e), e),
        )

        return JavaScriptResult(
            files=sorted(found["files"]),
            endpoints=endpoints,
            urls=sorted(found["urls"]),
            domains=sorted(found["domains"]),
            source_maps=sorted(found["maps"]),
            findings=ordered,
            secrets=[
                f"{f['severity']} {f['type']}: {mask(f)}" for f in ordered
                if f["severity"] in ("CRITICAL", "HIGH", "MEDIUM")
            ],
        )

    def _page(self, context: ScanContext, url: str) -> dict:

        data = self._empty()
        response = self.downloader.download(context, url, common.MAX_JS_SIZE)

        if response is None or "html" not in response[1]:
            return data

        for tag in BeautifulSoup(response[0], "html.parser").find_all("script"):

            if tag.get("src"):

                absolute = urljoin(url, tag["src"])

                if in_scope(context, absolute):
                    data["next"].add(absolute)

            elif tag.string:

                self._analyze(data, tag.string, f"{url} (inline script)")

        return data

    def _script(self, context: ScanContext, url: str) -> dict:

        data = self._empty()
        response = self.downloader.download(context, url, common.MAX_JS_SIZE)

        # A 200 HTML page is usually a "not found" fallback
        if response is None or "html" in response[1]:
            return data

        text = response[0]
        data["files"].add(url)
        self._analyze(data, text, url)

        for match in regex.JS_REF.finditer(text):

            reference = match.group(1)

            if "/" in reference:

                absolute = urljoin(url, reference)

                if in_scope(context, absolute):
                    data["next"].add(absolute)

        self._source_map(context, data, url, text)

        return data

    def _source_map(self, context: ScanContext, data: dict, url: str, text: str) -> None:

        comment = regex.SOURCE_MAP.findall(text[-2000:])
        reference = comment[-1] if comment else url.split("?")[0] + ".map"

        try:

            if reference.startswith("data:"):
                raw = base64.b64decode(reference.split("base64,", 1)[1]).decode(
                    "utf-8", errors="replace"
                )
                map_url = f"{url} (inline map)"

            else:
                map_url = urljoin(url, reference)
                response = self.downloader.download(context, map_url, common.MAX_MAP_SIZE)

                if response is None:
                    return

                raw = response[0]

            document = json.loads(raw)
            names = document["sources"]
            contents = document.get("sourcesContent") or []

        except (ValueError, KeyError, IndexError, TypeError):
            return

        if not regex.LIBRARY.search(map_url):
            data["maps"].add(map_url)

        for name, content in zip(names, contents):

            if content and "node_modules" not in str(name):
                self._analyze(data, content, f"{map_url} -> {name}")

    def _analyze(self, data: dict, text: str, source: str) -> None:

        endpoints, calls = self.endpoints.extract(text)
        urls, domains = self.urls.extract(text)

        data["endpoints"] |= endpoints
        data["calls"] |= calls
        data["urls"] |= urls
        data["domains"] |= domains
        data["findings"] += self.secrets.extract(text, source)

    @staticmethod
    def _empty() -> dict:

        return {"files": set(), "endpoints": set(), "calls": set(), "urls": set(),
                "domains": set(), "maps": set(), "next": set(), "findings": []}

    @staticmethod
    def _merge(found: dict, findings: dict, data: dict) -> None:

        for key in found:
            found[key] |= data[key]

        for item in data["findings"]:
            findings.setdefault((item["type"], item["value"]), item)


def mask(finding: dict) -> str:
    """
    Hide the middle of credentials. LOW/INFO values are shown as is.
    """

    value = finding["value"]

    if finding["severity"] in ("LOW", "INFO"):
        return value

    if finding["type"] == "Private key":
        return value.split("-----")[1] + " (hidden)"

    keep = min(6, len(value) // 4)

    return f"{value[:keep]}…{value[-keep:]}" if keep else "…"
