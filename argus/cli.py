"""Argus CLI — Typer app declaring the user-facing commands."""

from __future__ import annotations

import asyncio
from pathlib import Path

import typer
from rich.console import Console

from argus.crawler import CrawlOrchestrator
from argus.models import CrawlConfig, SeedRedirectError
from argus.reporter import Reporter

app = typer.Typer(
    name="argus",
    help=(
        "Argus — recursively crawl every reachable link in a web application "
        "using a real Chromium browser."
    ),
    add_completion=False,
    no_args_is_help=True,
)

console = Console()


def _validate_url(value: str) -> str:
    if not value.startswith(("http://", "https://")):
        raise typer.BadParameter("must start with http:// or https://")
    return value


async def _crawl_async(
    url: str,
    depth: int | None,
    report: Path | None,
    auth_timeout: int,
    auth_detect: bool,
) -> None:
    config = CrawlConfig(
        seed_url=url,
        depth=depth,
        auth_timeout_s=auth_timeout,
        auth_detect=auth_detect,
    )
    reporter = Reporter(config, output_path=report)
    orch = CrawlOrchestrator(config, reporter=reporter)
    try:
        async for result in orch:
            reporter.on_result(result)
    finally:
        await orch.aclose()
    reporter.set_metadata(
        seed_url_requested=orch._seed_url_requested,
        seed_url_effective=orch._seed_url_effective,
        scope_rebased=orch._scope_rebased,
    )
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    console.print()  # leading blank line
    console.rule("[bold]Argus complete[/bold]")  # horizontal rule marker
    console.print(
        f"[green]Report written to {path}[/green] "
        f"([bold]{reporter.total_count}[/bold] pages, "
        f"hit_max_pages={orch.hit_max_pages})"
    )


@app.command()
def crawl(
    url: str = typer.Option(
        ...,
        "--url",
        callback=_validate_url,
        help="Seed URL to crawl (must be http or https).",
    ),
    depth: int | None = typer.Option(
        None,
        "--depth",
        help="Maximum crawl depth in hops from seed. Omit for unlimited.",
        min=0,
    ),
    report: Path | None = typer.Option(  # noqa: B008
        None,
        "--report",
        help="Output path for the JSON report. Defaults to ./argus-report.json.",
    ),
    auth_timeout: int = typer.Option(
        120,
        "--auth-timeout",
        min=1,
        help="Seconds to wait for user to log in at an authentication wall (default 120).",
    ),
    auth_detect: bool = typer.Option(
        True,
        "--auth-detect/--no-auth-detect",
        help="Enable/disable authentication-wall detection (default enabled).",
    ),
) -> None:
    """Start a recursive crawl from the given URL."""
    try:
        asyncio.run(
            _crawl_async(
                url=url,
                depth=depth,
                report=report,
                auth_timeout=auth_timeout,
                auth_detect=auth_detect,
            )
        )
    except SeedRedirectError as e:
        raise typer.BadParameter(str(e)) from None
    except KeyboardInterrupt:
        raise typer.Exit(code=130) from None
    except Exception as exc:
        if "Connection closed" in str(exc):
            raise typer.Exit(code=130) from None
        raise


if __name__ == "__main__":
    app()
