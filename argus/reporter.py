"""Output reporter for the Argus crawler.
Caller contract::

    reporter = Reporter(config)
    async for r in CrawlOrchestrator(config):
        reporter.on_result(r)
    reporter.set_metadata(...)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
"""

from __future__ import annotations

import json
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from rich.console import Console

from argus import __version__
from argus.constants import MAX_PAGES_DEFAULT
from argus.models import CrawlConfig, CrawlResult

__all__ = ["Reporter", "SCHEMA_VERSION", "AssetRef", "ExternalRef"]


SCHEMA_VERSION = 3 


@dataclass(slots=True)
class AssetRef:
    url: str
    resource_type: str
    found_at: list[str]


@dataclass(slots=True)
class ExternalRef:
    url: str
    status_code: int | None
    page_title: str | None
    links_found: list[str]
    error: str | None
    found_at: list[str]

class Reporter:
    __slots__ = (
        "_config",
        "_output_path",
        "_results",
        "_started_at",
        "_console",
        "_metadata",
        "_assets",
        "_external",
        "_auth",
    )

    def __init__(self, config: CrawlConfig, output_path: Path | None = None) -> None:
        # Asserts intentional — argus is not run with python -O.
        assert config is not None, "config must not be None"
        self._config = config
        self._output_path = output_path or (Path.cwd() / "argus-report.json")
        self._results: list[CrawlResult] = []
        self._started_at = self._now_iso()
        # highlight=False prevents rich's regex highlighter from overriding the
        # explicit [200]/[ERR] badge colors. soft_wrap=True prevents URL
        # truncation on narrow terminals.
        self._console = Console(highlight=False, soft_wrap=True)
        self._metadata: dict[str, str | bool | list[str]] = {
            "seed_url_requested": config.seed_url,
            "seed_url_effective": config.seed_url,
            "scope_rebased": False,
        }
        self._assets: dict[str, AssetRef] = {}
        self._external: dict[str, ExternalRef] = {}
        self._auth: dict = {
            "required": False,
            "authenticated_from": None,
            "events": [],
            "walls": [],
        }

    _AUTH_EVENT_TYPES = frozenset({
        "wall_detected",
        "human_resumed",
        "wall_timeout",
        "wall_skipped",
        "wall_likely",
    })

    @staticmethod
    def _now_iso() -> str:
        return datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")

    @property
    def total_count(self) -> int:
        return len(self._results)

    @property
    def assets_count(self) -> int:
        return len(self._assets)

    @property
    def externals_count(self) -> int:
        return len(self._external)

    def set_metadata(self, **kwargs: str | bool | list[str]) -> None:
        allowed = {
            "seed_url_requested",
            "seed_url_effective",
            "scope_rebased",
            "external_hosts_skipped",
        }
        for k in kwargs:
            if k not in allowed:
                raise KeyError(
                    f"Reporter.set_metadata: unknown key {k!r}; allowed = {sorted(allowed)}"
                )
        self._metadata.update(kwargs)

    def add_asset(self, asset: AssetRef) -> None:
        existing = self._assets.get(asset.url)
        if existing is None:
            self._assets[asset.url] = asset
            return
        for fa in asset.found_at:
            if fa not in existing.found_at:
                existing.found_at.append(fa)

    def add_external(self, external: ExternalRef) -> None:
        existing = self._external.get(external.url)
        if existing is None:
            self._external[external.url] = external
            return
        for fa in external.found_at:
            if fa not in existing.found_at:
                existing.found_at.append(fa)

    def set_auth_required(self, *, authenticated_from: str) -> None:
        assert authenticated_from, "authenticated_from must be a non-empty URL"
        self._auth["required"] = True
        self._auth["authenticated_from"] = authenticated_from

    def add_auth_event(
        self,
        *,
        event_type: str,
        url: str,
        signal: str | None = None,
    ) -> None:
        # Belt-and-suspenders allowlist (mirrors set_metadata pattern).
        assert event_type in self._AUTH_EVENT_TYPES, (
            f"unknown event_type {event_type!r}; allowed: "
            f"{sorted(self._AUTH_EVENT_TYPES)}"
        )
        assert url, "url must be a non-empty string"
        self._auth["events"].append({
            "ts": self._now_iso(),
            "type": event_type,
            "url": url,
            "signal": signal,
        })

    def add_auth_wall(self, *, url: str, reason: str) -> None:
        assert url, "url must be a non-empty string"
        assert reason in {"timeout", "user_skip", "still_walled"}, (
            f"unknown reason {reason!r}; allowed: timeout, user_skip, still_walled"
        )
        self._auth["walls"].append({"url": url, "reason": reason})

    def on_result(self, result: CrawlResult) -> None:
        self._print_line(result)
        self._results.append(result)

    def _print_line(self, r: CrawlResult) -> None:
        if r.error is None:
            badge = rf"[green]\[{r.status_code}][/green]"
            tail = ""
        else:
            badge = r"[red]\[ERR][/red]"
            tail = f"  ({r.error})"
        indent = "  " * r.depth
        self._console.print(f"{badge} d={r.depth}  {indent}{r.url}{tail}")

    def finalize(self, hit_max_pages: bool = False) -> Path:
        finished_at = self._now_iso()
        envelope = {
            "schema_version": SCHEMA_VERSION,
            "argus_version": __version__,
            "assets": {
                "items": [asdict(a) for a in self._assets.values()],
                "count": len(self._assets),
            },
            # Defensive shallow copies of events/walls lists.
            "auth": {
                "required": self._auth["required"],
                "authenticated_from": self._auth["authenticated_from"],
                "events": list(self._auth["events"]),
                "walls": list(self._auth["walls"]),
            },
            "crawl": {
                "results": [asdict(r) for r in self._results],
                "total_count": len(self._results),
                "hit_max_pages": hit_max_pages,
                "depth": self._config.depth,
                "max_pages": MAX_PAGES_DEFAULT,
            },
            "external": {
                "items": [asdict(e) for e in self._external.values()],
                "count": len(self._external),
            },
            "metadata": {
                "seed_url": self._config.seed_url,
                "started_at": self._started_at,
                "finished_at": finished_at,
                **self._metadata,
            },
        }
        # encoding="utf-8" is explicit: without it,
        # Path.write_text uses locale-default encoding which may mangle
        # non-ASCII page_title or url chars on cp1252 systems.
        self._output_path.write_text(json.dumps(envelope, indent=2), encoding="utf-8")
        return self._output_path
