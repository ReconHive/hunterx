"""
Scope rules.

Patterns: "example.com" (exact host) or "*.example.com" (subdomains only).
--out-of-scope always wins. When --scope is given, hosts that belong to
the target's domain must match it. Third-party services used by modules
(crt.sh, GitHub, ...) are not affected.
"""

from __future__ import annotations

from urllib.parse import urlsplit


def host_of(value: str) -> str:

    try:
        parts = urlsplit(value if "://" in value else f"//{value}")
        return (parts.hostname or "").rstrip(".")
    except ValueError:
        return ""


def matches(host: str, patterns: list[str]) -> bool:

    for pattern in patterns:

        if pattern.startswith("*."):
            if host.endswith(pattern[1:]):
                return True

        elif host == pattern:
            return True

    return False


class Scope:

    def __init__(
        self,
        include: list[str],
        exclude: list[str],
        target: str,
    ) -> None:

        self.include = include
        self.exclude = exclude
        self.base = target.lower().removeprefix("www.")

    def allows(self, value: str) -> bool:
        """
        Is this host or URL one of the target's assets we may test?
        """

        host = host_of(value)

        if not host or matches(host, self.exclude):
            return False

        return not self.include or matches(host, self.include)

    def blocks(self, host: str) -> bool:
        """
        Should an HTTP request to this host be stopped?
        """

        host = host.lower().rstrip(".")

        if matches(host, self.exclude):
            return True

        family = host == self.base or host.endswith("." + self.base)

        return family and bool(self.include) and not matches(host, self.include)
