from __future__ import annotations

from urllib.parse import urljoin
from urllib.parse import urlsplit

import httpx

from hunterx.core.context import ScanContext


def in_scope(context: ScanContext, url: str) -> bool:
    """
    Only the target and its subdomains. Custom headers (cookies,
    tokens) must never be sent to third-party hosts.
    """

    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").lower()
    except ValueError:
        return False

    base = context.target.lower().removeprefix("www.")

    return parts.scheme in ("http", "https") and (
        host == base or host.endswith("." + base)
    )


class JavaScriptDownloader:

    def download(
        self,
        context: ScanContext,
        url: str,
        max_size: int,
    ) -> tuple[str, str] | None:
        """
        Returns (text, content_type). Redirects are followed by hand so
        every hop is scope-checked.
        """

        retries = 1

        for _ in range(6):

            if not in_scope(context, url):
                return None

            try:

                with context.http.client.stream(
                    "GET", url, follow_redirects=False
                ) as response:

                    if response.is_redirect:
                        url = urljoin(url, response.headers.get("Location", ""))
                        continue

                    if response.status_code != 200:
                        return None

                    body = bytearray()

                    for chunk in response.iter_bytes():

                        body += chunk

                        if len(body) > max_size:
                            context.logger.debug(f"Skipped (too large): {url}")
                            return None

                    return (
                        body.decode("utf-8", errors="replace"),
                        response.headers.get("Content-Type", "").lower(),
                    )

            except (httpx.HTTPError, httpx.InvalidURL):

                if not retries:
                    return None

                retries -= 1

        return None
