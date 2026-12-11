"""
HunterX Scan Engine
"""

from __future__ import annotations

from rich.markup import escape

from hunterx.cli.panels import scan_summary
from hunterx.cli.progress import progress

from hunterx.core.config import Config
from hunterx.core.container import ServiceContainer
from hunterx.core.context import ScanContext
from hunterx.core.events.events import (
    PluginFinished,
    PluginStarted,
    ScanFinished,
    ScanStarted,
)
from hunterx.core.hooks.logger import LoggerHook
from hunterx.core.logger import logger
from hunterx.core.result import ScanResult
from hunterx.core.scope import Scope
from hunterx.plugins.loader import PluginLoader

# plugin -> plugin whose data it needs
DEPENDENCIES = {
    "params": "crawler",
    "javascript": "crawler",
    "patch-diff-analyzer": "crawler",
    "takeover": "subdomain",
}

# plugin name -> attribute on ScanResult (when they differ)
RESULT_ATTRIBUTES = {
    "subdomain": "subdomains",
    "patch-diff-analyzer": "patchdiff",
}


class ScanEngine:
    """
    Coordinates all plugins.
    """

    def __init__(
        self,
        config: Config,
        result: ScanResult,
    ) -> None:

        self.config = config
        self.result = result
        self.plugins = PluginLoader().load()

    def _restore(
        self,
        context: ScanContext,
        name: str,
    ) -> bool:
        """
        Load a module's saved results. False if there is nothing usable.
        """

        if not context.workspace.exists(context.target, name):
            return False

        try:
            data = context.workspace.load(context.target, name)
        except ValueError:
            return False

        section = getattr(
            context.result,
            RESULT_ATTRIBUTES.get(name, name),
            None,
        )

        if section is None or not isinstance(data, dict):
            return False

        loaded = False

        for key, value in data.items():

            if hasattr(section, key):
                setattr(section, key, value)
                loaded = True

        return loaded

    def _resolve_dependencies(
        self,
        context: ScanContext,
        selected: list,
    ) -> list:

        names = {plugin.name for plugin in selected}
        selected = list(selected)

        for name, needed in DEPENDENCIES.items():

            if name not in names or needed in names:
                continue

            # Handle each dependency once
            names.add(needed)

            if self._restore(context, needed):

                logger.info(f"Loaded saved {needed} data.")
                continue

            plugin = self.plugins.get(needed)

            if plugin is not None:

                logger.info(f"No saved {needed} data, running it first.")
                selected.insert(0, plugin)

        return selected

    def _apply_scope(
        self,
        context: ScanContext,
        scope: Scope,
    ) -> None:
        """
        Remove out-of-scope assets before the next module uses them.
        """

        if not (scope.include or scope.exclude):
            return

        hosts = context.result.subdomains.hosts
        kept = [host for host in hosts if scope.allows(host)]

        if len(kept) != len(hosts):
            logger.info(f"Scope: removed {len(hosts) - len(kept)} host(s).")
            context.result.subdomains.hosts = kept

        # Third-party links are left alone; only the target's family
        context.result.crawler.urls = [
            url for url in context.result.crawler.urls
            if not url.startswith("http") or scope.allows(url)
        ]

    def run(
        self,
        target: str,
        plugins: list[str] | None = None,
        custom_headers: dict[str, str] | None = None,
        method: str = "GET",
    ) -> None:

        self.config.scope.target = target

        container = ServiceContainer(
            self.config,
        )

        try:
            self._run(container, target, plugins, custom_headers, method)
        finally:
            container.close()

    def _run(
        self,
        container: ServiceContainer,
        target: str,
        plugins: list[str] | None,
        custom_headers: dict[str, str] | None,
        method: str,
    ) -> None:

        container.hooks.register(
            LoggerHook(),
        )

        selected = self.plugins.select(
            plugins,
        )

        if plugins and not selected:

            logger.warning("No matching plugins were found.")
            return

        context = ScanContext(
            target=target,
            config=self.config,
            result=self.result,
            container=container,
            http=container.http,
            dns=container.dns,
            events=container.events,
            metrics=container.metrics,
            progress=container.progress,
            cache=container.cache,
            workspace=container.workspace,
            selected_plugins=selected,
            custom_headers=custom_headers or {},
            method=method.upper(),
        )

        selected = list(selected)

        if self.config.scanner.resume:

            done = [p for p in selected if self._restore(context, p.name)]

            for plugin in done:
                logger.info(f"Resume: {plugin.name} already done, skipped.")
                selected.remove(plugin)

        selected = self._resolve_dependencies(
            context,
            selected,
        )

        context.selected_plugins = selected

        scope = Scope(
            self.config.scope.include,
            self.config.scope.exclude,
            target,
        )

        self._apply_scope(context, scope)

        if not selected:

            logger.success("Nothing left to run.")
            return

        container.hooks.before_scan(context)

        context.events.publish(
            ScanStarted(target=target)
        )

        task = progress.add_task(
            "Running plugins...",
            total=len(selected),
        )

        for plugin in selected:

            progress.update(
                task,
                description=f"[bold cyan]{plugin.name.upper()}",
            )

            container.hooks.before_plugin(context, plugin)

            context.events.publish(
                PluginStarted(plugin=plugin.name)
            )

            # One failing module must not stop the whole scan
            try:
                plugin.run(context)
            except Exception as exc:
                logger.error(
                    escape(f"{plugin.name} failed: {type(exc).__name__}: {exc}")
                )

            context.events.publish(
                PluginFinished(plugin=plugin.name)
            )

            container.hooks.after_plugin(context, plugin)

            self._apply_scope(context, scope)

            progress.advance(task)

        progress.remove_task(task)

        context.events.publish(
            ScanFinished(target=target)
        )

        container.hooks.after_scan(context)

        scan_summary(context)
