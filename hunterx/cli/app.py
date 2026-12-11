from __future__ import annotations

from difflib import get_close_matches
from pathlib import Path
from urllib.parse import urlsplit

import typer
from rich.markup import escape
from rich.table import Table

from hunterx.cli.banner import print_banner
from hunterx.cli.catalog import MODULES, NAMES
from hunterx.cli.console import console
from hunterx.cli.help import MainHelp, ScanHelp
from hunterx.core.application import HunterX
from hunterx.core.logger import logger
from hunterx.core.output.manager import OutputManager
from hunterx.core.scope import Scope
from hunterx.modules.ports.common import parse_ports

_CONTEXT = {"help_option_names": ["-h", "--help"]}

_FORMATS = {".json": "json", ".md": "md"}

_COMMON_PORTS = [
    21, 22, 23, 25, 53, 80, 110, 143, 443, 445,
    993, 995, 1433, 3306, 3389, 5432, 6379, 8080, 8443, 27017,
]

# Explicit switches override these.
_PROFILES = {
    "fast": {"depth": 1, "max_pages": 30, "timeout": 5.0, "retries": 1,
             "ports": _COMMON_PORTS},
    "normal": {},
    "deep": {"depth": 4, "max_pages": 500, "retries": 3,
             "ports": list(range(1, 5001))},
}

app = typer.Typer(
    name="hunterx",
    cls=MainHelp,
    help="[bold cyan]HunterX[/bold cyan] — modular reconnaissance "
    "framework for bug bounty and security research.",
    no_args_is_help=True,
    add_completion=False,
    rich_markup_mode="rich",
    context_settings=_CONTEXT,
)


def _show_version(value: bool) -> None:

    if value:
        console.print(f"HunterX {HunterX.VERSION}")
        raise typer.Exit()


@app.callback()
def main(
    show_version: bool = typer.Option(
        False,
        "--version",
        "-V",
        callback=_show_version,
        is_eager=True,
        help="Show the version and exit.",
    ),
) -> None:
    pass


def _fail(message: str) -> None:

    console.print(f"\n[error]✗ {escape(message)}[/error]")

    raise typer.Exit(code=1)


def _csv(value: str | None) -> list[str]:

    return [item.strip() for item in (value or "").split(",") if item.strip()]


def _modules_option(value: str | None) -> list[str]:

    names = list(dict.fromkeys(name.lower() for name in _csv(value)))

    for name in names:

        if name not in NAMES:

            close = get_close_matches(name, NAMES, n=1)
            hint = f" Did you mean '{close[0]}'?" if close else " See: hunterx modules"

            _fail(f"Unknown module '{name}'.{hint}")

    return names


def _patterns(value: str | None) -> list[str]:

    patterns = [item.lower().rstrip(".") for item in _csv(value)]

    for pattern in patterns:

        name = pattern.removeprefix("*.")

        if not name or not all(c.isalnum() or c in ".-_" for c in name):
            _fail(f"Invalid scope pattern '{pattern}'. Use example.com or *.example.com")

    return patterns


def _read_targets(path: str) -> list[str]:

    file = Path(path)

    if not file.is_file():
        _fail(f"Target list not found: {path}")

    return [
        line.strip()
        for line in file.read_text(encoding="utf-8-sig").splitlines()
        if line.strip() and not line.strip().startswith("#")
    ]


def _clean_target(value: str) -> str:
    """
    Accept a pasted URL and reduce it to a bare host. The target is
    also used as a workspace folder name, so it must be safe.
    """

    text = value.strip()

    try:
        parts = urlsplit(text if "://" in text else f"//{text}")
        host, port = parts.hostname, parts.port
    except ValueError:
        host, port = None, None

    if port is not None:
        _fail("Do not put a port in the target. Use -P with the portscanner module.")

    if (
        not host
        or host.startswith(".")
        or ".." in host
        or not all(c.isalnum() or c in ".-_" for c in host)
    ):
        _fail(f"Invalid target: {value}")

    return host


@app.command("help")
def help_command(
    ctx: typer.Context,
    command: str | None = typer.Argument(None, help="Command to explain, e.g. scan"),
) -> None:
    """
    Show help, optionally for one command.
    """

    root = ctx.parent

    if command is None:
        text = root.get_help()

        if text:
            console.print(text)

        return

    target = root.command.get_command(root, command)

    if target is None:
        _fail(f"Unknown command: {command}")

    with target.make_context(command, [], parent=root, resilient_parsing=True) as sub:

        text = sub.get_help()

        if text:
            console.print(text)


@app.command()
def version() -> None:
    """
    Show HunterX version.
    """

    print_banner()
    console.print()


@app.command()
def author() -> None:
    """
    Show HunterX author.
    """

    print_banner()
    console.print("\n[header]Author[/header] : Alireza\n")


@app.command()
def modules() -> None:
    """
    List available modules.
    """

    table = Table(border_style="border", header_style="header")

    table.add_column("Module", style="plugin", no_wrap=True)
    table.add_column("What it does")
    table.add_column("Needs", style="warning")
    table.add_column("Try it (after: hunterx scan example.com)", style="info")

    for name, description, needs, example in MODULES:

        table.add_row(name, description, needs or "-", example)

    console.print(table)


@app.command(
    cls=ScanHelp,
    no_args_is_help=True,
)
def scan(
    target: str | None = typer.Argument(
        None,
        help="Domain, IP or URL. Example: example.com",
    ),
    target_list: str | None = typer.Option(
        None, "--list", "-l",
        help="File with one target per line.",
        rich_help_panel="Target & Modules",
    ),
    scope: str | None = typer.Option(
        None, "--scope",
        help='Allowed hosts: "example.com,*.example.com"',
        rich_help_panel="Scope",
    ),
    out_of_scope: str | None = typer.Option(
        None, "--out-of-scope",
        help="Hosts never to test. Wins over --scope.",
        rich_help_panel="Scope",
    ),
    profile: str = typer.Option(
        "normal", "--profile",
        help="fast | normal | deep (depth, pages, timeout, ports).",
        rich_help_panel="Target & Modules",
    ),
    resume: bool = typer.Option(
        False, "--resume",
        help="Skip modules that already have saved results.",
        rich_help_panel="Target & Modules",
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v",
        help="Show skipped requests and debug lines.",
        rich_help_panel="Output",
    ),
    silent: bool = typer.Option(
        False, "--silent",
        help="Only errors and one summary line per target.",
        rich_help_panel="Output",
    ),
    plugins: str | None = typer.Option(
        None, "--plugins", "-p",
        help="Modules to run, comma separated. Default: all.",
        rich_help_panel="Target & Modules",
    ),
    exclude: str | None = typer.Option(
        None, "--exclude", "-e",
        help="Modules to skip, comma separated.",
        rich_help_panel="Target & Modules",
    ),
    fresh: bool = typer.Option(
        False, "--fresh",
        help="Delete this target's saved results before scanning.",
        rich_help_panel="Target & Modules",
    ),
    output: str | None = typer.Option(
        None, "--output", "-o",
        help="Save a report (.json or .md).",
        rich_help_panel="Output",
    ),
    no_banner: bool = typer.Option(
        False, "--no-banner",
        help="Hide the logo.",
        rich_help_panel="Output",
    ),
    method: str = typer.Option(
        "GET", "--method", "-X",
        help="HTTP method for the http module's request.",
        rich_help_panel="Network",
    ),
    headers: list[str] | None = typer.Option(
        None, "--header", "-H",
        help='Custom header "Key: Value". Repeatable.',
        rich_help_panel="Network",
    ),
    proxy: str | None = typer.Option(
        None, "--proxy",
        help="Proxy URL, e.g. http://127.0.0.1:8080",
        rich_help_panel="Network",
    ),
    insecure: bool = typer.Option(
        False, "--insecure", "-k",
        help="Skip TLS verification (needed for Burp's certificate).",
        rich_help_panel="Network",
    ),
    rate_limit: float | None = typer.Option(
        None, "--rate-limit", min=0.1,
        help="Max HTTP requests per second (shared client only; "
        "not DNS or port scans).",
        rich_help_panel="Network",
    ),
    timeout: float | None = typer.Option(
        None, "--timeout", "-t", min=0.1,
        help="HTTP and DNS timeout in seconds.",
        rich_help_panel="Network",
    ),
    retries: int | None = typer.Option(
        None, "--retries", min=0,
        help="HTTP retries per request.",
        rich_help_panel="Network",
    ),
    threads: int | None = typer.Option(
        None, "--threads", min=1,
        help="Worker threads. Default: 50.",
        rich_help_panel="Network",
    ),
    depth: int | None = typer.Option(
        None, "--depth", min=0,
        help="Crawl depth. Default: 2.",
        rich_help_panel="Module: crawler",
    ),
    max_pages: int | None = typer.Option(
        None, "--max-pages", min=1,
        help="Page limit. Default: 100.",
        rich_help_panel="Module: crawler",
    ),
    wordlist: str | None = typer.Option(
        None, "--wordlist",
        help="Custom wordlist file.",
        rich_help_panel="Module: directory",
    ),
    extensions: str | None = typer.Option(
        None, "--extensions", "-x",
        help="Extensions to append, e.g. php,txt,bak",
        rich_help_panel="Module: directory",
    ),
    dir_threads: int | None = typer.Option(
        None, "--dir-threads", min=1,
        help="Threads for this module only.",
        rich_help_panel="Module: directory",
    ),
    ports: str | None = typer.Option(
        None, "--ports", "-P",
        help="22 | 22,25 | 1-1000 | - (all ports)",
        rich_help_panel="Module: portscanner",
    ),
    repo: str | None = typer.Option(
        None, "--repo",
        help="GitHub repo as owner/name. Default: auto-discover.",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    commit: str | None = typer.Option(
        None, "--commit",
        help="Commit SHA to analyze.",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    pr: int | None = typer.Option(
        None, "--pr",
        help="Pull request number to analyze.",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    github_token: str | None = typer.Option(
        None, "--github-token", envvar="GITHUB_TOKEN",
        help="GitHub token (higher rate limits).",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    patch_extensions: str | None = typer.Option(
        None, "--patch-extensions",
        help="File types to compare, e.g. py,js,php",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    max_candidates: int = typer.Option(
        25, "--max-candidates", min=1,
        help="Max suggested paths.",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
    similarity_threshold: float = typer.Option(
        0.72, "--similarity-threshold", min=0.0, max=1.0,
        help="Fuzzy-match threshold.",
        rich_help_panel="Module: patch-diff-analyzer",
    ),
) -> None:
    """
    Run a scan against a target you are authorized to test.
    """

    #
    # Validate everything BEFORE scanning
    #

    if bool(target) == bool(target_list):
        _fail("Give either a target or -l targets.txt")

    targets = list(dict.fromkeys(
        _clean_target(item)
        for item in (_read_targets(target_list) if target_list else [target])
    ))

    if not targets:
        _fail("The target list is empty.")

    include = _patterns(scope)
    exclude_hosts = _patterns(out_of_scope)

    for item in list(targets):

        if Scope([], exclude_hosts, item).blocks(item):
            console.print(f"[warning]! {item} is out of scope, skipped.[/warning]")
            targets.remove(item)

        elif include and not Scope(include, [], item).allows(item):
            console.print(
                f"[warning]! {item} does not match --scope: web requests "
                f"to it will be blocked.[/warning]"
            )

    if not targets:
        _fail("No target left in scope.")

    settings = _PROFILES.get(profile.lower())

    if settings is None:
        _fail("Unknown profile. Use fast, normal or deep.")

    if fresh and resume:
        _fail("--fresh and --resume cannot be used together.")

    if verbose and silent:
        _fail("--verbose and --silent cannot be used together.")

    selected = _modules_option(plugins)
    skipped = _modules_option(exclude)

    if skipped:

        selected = [n for n in (selected or NAMES) if n not in skipped]

        if not selected:
            _fail("--exclude removed every module.")

        for name, _, needs, _ in MODULES:

            if name in selected and needs in skipped:

                console.print(
                    f"[warning]! {name} needs {needs}: it will still run "
                    f"if no saved results exist.[/warning]"
                )

    fmt = None

    if output:

        fmt = _FORMATS.get(Path(output).suffix.lower())

        if fmt is None:
            _fail("Unsupported output format. Use .json or .md")

    if wordlist and not Path(wordlist).is_file():
        _fail(f"Wordlist not found: {wordlist}")

    custom_headers: dict[str, str] = {}

    for header in headers or []:

        key, separator, value = header.partition(":")

        if not separator or not key.strip():
            _fail(f'Invalid header "{header}". Format: "Key: Value"')

        custom_headers[key.strip()] = value.strip()

    if proxy and not proxy.startswith(("http://", "https://")):
        _fail("Proxy must start with http:// or https://")

    parsed_ports = None

    if ports:

        try:
            parsed_ports = parse_ports(ports)
        except ValueError:
            _fail("Invalid ports. Example: 22 or 22,25 or 1-1000 or -")

        if not parsed_ports:
            _fail("No valid ports parsed from input.")

        if len(parsed_ports) > 5000:

            console.print(
                f"\n[warning]This will scan {len(parsed_ports)} ports on "
                f"{', '.join(targets[:3])}. It is slow and may trigger IDS/IPS alerts.[/warning]"
            )

            if not typer.confirm("Continue?"):
                raise typer.Exit(code=0)

    #
    # Configure
    #

    logger.verbose = verbose

    if not no_banner and not silent:
        print_banner()

    hunter = HunterX()
    config = hunter.config

    config.http.headers = custom_headers
    config.http.proxy = proxy
    config.http.verify = not insecure
    config.http.rate_limit = rate_limit
    config.scope.include = include
    config.scope.exclude = exclude_hosts
    config.scanner.resume = resume

    # Explicit switch first, then profile, then the built-in default
    depth = settings.get("depth") if depth is None else depth
    max_pages = max_pages or settings.get("max_pages")
    timeout = timeout or settings.get("timeout")
    retries = settings.get("retries") if retries is None else retries
    parsed_ports = parsed_ports or settings.get("ports")

    if depth is not None:
        config.crawler.depth = depth

    if max_pages is not None:
        config.crawler.max_pages = max_pages

    if timeout is not None:
        config.http.timeout = timeout
        config.dns.timeout = timeout

    if retries is not None:
        config.http.retries = retries

    if threads is not None:
        config.scanner.workers = threads

    if dir_threads is not None:
        config.directory.threads = dir_threads

    if extensions:
        config.directory.extensions = [e.lstrip(".") for e in _csv(extensions)]

    config.patchdiff.repo = repo
    config.patchdiff.commit = commit
    config.patchdiff.pr = pr
    config.patchdiff.max_candidates = max_candidates
    config.patchdiff.similarity_threshold = similarity_threshold

    if github_token is not None:
        config.patchdiff.token = github_token

    if patch_extensions:
        config.patchdiff.extensions = [e.lstrip(".") for e in _csv(patch_extensions)]

    if parsed_ports:
        config.ports.ports = parsed_ports

    #
    # Run
    #

    failed = 0
    console.quiet = silent

    try:

        for item in targets:

            config.scope.target = item

            try:

                hunter.run(
                    target=item,
                    plugins=selected or None,
                    custom_headers=custom_headers,
                    method=method,
                    wordlist=wordlist,
                    fresh=fresh,
                )

            except Exception as exc:

                failed += 1
                logger.error(escape(f"{item}: {type(exc).__name__}: {exc}"))
                continue

            report = None

            if fmt:

                path = Path(output)

                # One report per target when scanning a list
                if len(targets) > 1:
                    path = path.with_name(f"{path.stem}_{item}{path.suffix}")

                OutputManager().write(fmt, hunter.result, str(path))
                report = str(path)
                console.print(f"\n[success]✓ Report saved to[/success] {escape(report)}")

            if silent:

                result = hunter.result

                print(
                    f"{item}: subdomains={len(result.subdomains.hosts)} "
                    f"urls={len(result.crawler.urls)} "
                    f"js_findings={len(getattr(result.javascript, 'findings', []))}"
                    + (f" report={report}" if report else "")
                )

    except KeyboardInterrupt:

        console.quiet = False
        console.print("\n[warning]Interrupted. Use --resume to continue.[/warning]")

        raise typer.Exit(code=130)

    finally:

        console.quiet = False

    if failed:
        raise typer.Exit(code=1)


if __name__ == "__main__":
    app()
