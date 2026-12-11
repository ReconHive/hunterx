from __future__ import annotations

import base64
import json
import math
from bisect import bisect_right
from collections import Counter
from urllib.parse import urlsplit

from hunterx.modules.javascript import regex


def _entropy(value: str) -> float:

    total = len(value)

    return -sum(
        (n / total) * math.log2(n / total) for n in Counter(value).values()
    )


def _is_jwt(token: str) -> bool:

    try:
        header = token.split(".")[0]
        data = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
        return "alg" in data
    except Exception:
        return False


def _noise_host(host: str) -> bool:

    return any(host == n or host.endswith("." + n) for n in regex.NOISE_HOSTS)


class SecretExtractor:
    """
    Secrets and sensitive data, with severity and position.
    """

    def extract(self, text: str, source: str) -> list[dict]:

        findings: list[dict] = []
        seen: set[str] = set()
        newlines = [i for i, char in enumerate(text) if char == "\n"]

        def add(severity: str, name: str, match) -> None:

            value = match.group(1)

            if value in seen:
                return

            seen.add(value)

            index = bisect_right(newlines, match.start(1))
            start = newlines[index - 1] + 1 if index else 0

            findings.append(
                {
                    "severity": severity,
                    "type": name,
                    "value": value,
                    "source": source,
                    "line": index + 1,
                    "column": match.start(1) - start + 1,
                }
            )

        for severity, name, pattern in regex.SECRETS:

            for match in pattern.finditer(text):

                value = match.group(1)

                if name != "Private key" and regex.PLACEHOLDER.search(value):
                    continue

                if name == "JWT" and not _is_jwt(value):
                    continue

                if name == "Bearer token" and not any(c.isdigit() for c in value):
                    continue

                add(severity, name, match)

        for match in regex.GENERIC.finditer(text):

            value = match.group(1)

            if (
                regex.PLACEHOLDER.search(value)
                or value.startswith(("/", "http", "."))
                or not any(c.isdigit() for c in value)
                or not any(c.isalpha() for c in value)
                or _entropy(value) < 3.0
            ):
                continue

            add("MEDIUM", "Hardcoded credential", match)

        for severity, name, pattern in regex.LEAKS:

            for match in pattern.finditer(text):

                value = match.group(1)

                if name == "Email address" and (
                    regex.PLACEHOLDER.search(value)
                    or regex.LIBRARY.search(source)
                    # "password@host" inside a connection URL
                    or any(value in other for other in seen)
                    or regex.STATIC.search(value)
                    or _noise_host(value.split("@")[1].lower())
                ):
                    continue

                add(severity, name, match)

        return findings


class EndpointExtractor:
    """
    API paths and the HTTP method used to call them, when visible.
    """

    def extract(self, text: str) -> tuple[set[str], set[str]]:

        endpoints: set[str] = set()
        calls: set[str] = set()

        for match in regex.PATH.finditer(text):

            path = match.group(1)

            if len(path.strip("./")) > 1 and not path.startswith("//") \
                    and not regex.STATIC.search(path) \
                    and not regex.NOISE_PATH.search(path):
                endpoints.add(path)

        found = [(m.group(1), m.group(2)) for m in regex.CALL.finditer(text)]
        found += [(m.group(2) or "GET", m.group(1)) for m in regex.FETCH.finditer(text)]
        found += [(m.group(1), m.group(2)) for m in regex.XHR.finditer(text)]

        for method, path in found:

            # .get("name") on a Map or cache is not a request
            if "/" in path and not regex.STATIC.search(path):
                calls.add(f"{method.upper()} {path}")
                endpoints.add(path)

        return endpoints, calls


class URLExtractor:

    def extract(self, text: str) -> tuple[set[str], set[str]]:

        urls: set[str] = set()
        hosts: set[str] = set()

        for match in regex.URL.finditer(text):

            url = match.group(1).rstrip(".,;")

            try:
                host = urlsplit(url).hostname or ""
            except ValueError:
                continue

            if "." in host and not _noise_host(host):
                urls.add(url)
                hosts.add(host)

        return urls, hosts