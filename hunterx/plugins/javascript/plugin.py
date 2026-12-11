from __future__ import annotations

import time

from rich.table import Table
from rich.text import Text

from hunterx.cli.console import console
from hunterx.cli.tables import key_value
from hunterx.core.context import ScanContext
from hunterx.modules.javascript import common
from hunterx.modules.javascript.scanner import JavaScriptScanner
from hunterx.modules.javascript.scanner import mask
from hunterx.plugins.base import Plugin

_STYLE = {"CRITICAL": "bold white on red", "HIGH": "error",
          "MEDIUM": "warning", "LOW": "info", "INFO": "subtitle"}


def _list(title: str, rows: list[str], limit: int) -> None:

    if not rows:
        return

    table = Table(title=title, title_style="header", border_style="border")
    table.add_column("#", justify="right", style="subtitle")
    table.add_column(title, overflow="fold")

    for index, row in enumerate(rows[:limit], start=1):
        table.add_row(str(index), Text(row))

    if len(rows) > limit:
        table.caption = f"+ {len(rows) - limit} more in javascript.json"

    console.print(table)


class JavaScriptPlugin(Plugin):

    name = "javascript"

    def __init__(self) -> None:

        self.scanner = JavaScriptScanner()

    def run(self, context: ScanContext) -> None:

        context.logger.info("Analyzing JavaScript...")

        start = time.perf_counter()
        result = self.scanner.scan(context)
        elapsed = time.perf_counter() - start

        context.result.javascript = result
        self.save_workspace(context, result)

        if not result.files and not result.findings and not result.endpoints:
            context.logger.warning("No JavaScript found to analyze.")
            return

        counts = ", ".join(
            f"{sum(f['severity'] == s for f in result.findings)} {s.lower()}"
            for s in common.SEVERITIES
        )

        key_value(
            "JavaScript Analysis Summary",
            [
                ("JS files", len(result.files)),
                ("Source maps exposed", len(result.source_maps)),
                ("Endpoints", len(result.endpoints)),
                ("External URLs", len(result.urls)),
                ("Findings", counts),
                ("Elapsed", f"{elapsed:.2f}s"),
            ],
        )

        if result.findings:

            table = Table(title="Findings", title_style="header",
                          border_style="border", show_lines=True)
            table.add_column("Severity", no_wrap=True)
            table.add_column("Type")
            table.add_column("Value", overflow="fold")
            table.add_column("Location", overflow="fold", style="subtitle")

            for item in result.findings[:50]:

                table.add_row(
                    Text(item["severity"], style=_STYLE[item["severity"]]),
                    item["type"],
                    Text(mask(item)),
                    Text(f"{item['source']}:{item['line']}:{item['column']}"),
                )

            if len(result.findings) > 50:
                table.caption = f"+ {len(result.findings) - 50} more in javascript.json"

            console.print(table)

        else:

            context.logger.success("No secrets or sensitive data matched.")

        _list("Source maps", result.source_maps, 10)
        _list("Endpoints", result.endpoints, 30)
        _list("Domains", result.domains, 20)

        context.logger.info(
            f"Full values (unmasked): .hunterx/{context.target}/javascript.json"
        )
