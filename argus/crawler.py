"""Crawl orchestrator for the Argus crawler. We'll use good ol' BFS."""

from __future__ import annotations

import asyncio
import collections
import sys
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from urllib.parse import urlparse

from playwright.async_api import Error as PlaywrightError  # defensive wrap (Open Q 5)

from argus.auth import AuthSignal, classify, matches_login_path, path_hints_login
from argus.auth_pause import PauseTimeout, wait_for_user_resume
from argus.browser import BrowserManager
from argus.constants import MAX_EXTERNAL_HOSTS_DEFAULT, MAX_PAGES_DEFAULT
from argus.extractor import normalize_url
from argus.models import CrawlConfig, CrawlResult, SeedRedirectError
from argus.processor import ProcessResult, probe_auth_dom, process_page
from argus.reporter import AssetRef, ExternalRef, Reporter
from argus.scope import ScopeFilter

__all__ = [
    "CrawlOrchestrator",
    "crawl",
    "MAX_PAGES_DEFAULT",
    "SeedRedirectError",
    "_canonical_host",
]


def _canonical_host(u: str) -> str:
    return (urlparse(u).hostname or "").lower().removeprefix("www.")


class CrawlOrchestrator:
    """Async BFS orchestrator over Playwright. Async-iterable.

    Lifecycle::

        async for result in CrawlOrchestrator(config):
            print(result.url)

        # OR collect-all form:
        results = await CrawlOrchestrator(config).collect()
    """

    __slots__ = (
        "_config",
        "_scope",
        "hit_max_pages",
        "_seed_url_requested",
        "_seed_url_effective",
        "_scope_rebased",
        "_reporter",
        "_external_queue",
        "_seen_external_hosts",
        "_skipped_external_hosts",
        "_auth_active",
        "_authenticated_from",
        "_walls_user_skipped",
        "_gen",
    )

    def __init__(self, config: CrawlConfig, reporter: Reporter | None = None) -> None:
        assert config is not None, "config must not be None"
        self._config = config
        self._scope = ScopeFilter.from_config(config)
        self.hit_max_pages = False
        self._seed_url_requested = config.seed_url
        self._seed_url_effective = config.seed_url
        self._scope_rebased = False
        self._reporter = reporter
        self._external_queue: dict[str, list[str]] = {}
        self._seen_external_hosts: set[str] = set()
        self._skipped_external_hosts: set[str] = set()
        self._auth_active: bool = False
        self._authenticated_from: str | None = None
        self._walls_user_skipped: bool = False
        self._gen: AsyncIterator[CrawlResult] | None = None

    @staticmethod
    def _describe_signal(
        status: int | None,
        page_url: str,
        has_password: bool,
        has_login_button: bool = False,
        path_hint: bool = False,
    ) -> str:
        # Build a short diagnostic label for the auth.events[] signal field.
        parts: list[str] = []
        if status == 401:
            parts.append("http_401")
        if status == 403:
            parts.append("http_403")
        if matches_login_path(page_url):
            parts.append("login_path")
        if has_password:
            parts.append("password_input")
        if has_login_button:
            parts.append("login_button")
        if path_hint:
            parts.append("path_hint")
        return "+".join(parts) if parts else "none"

    def __aiter__(self) -> AsyncIterator[CrawlResult]:
        if self._gen is not None:
            raise RuntimeError(
                "CrawlOrchestrator is already iterating; "
                "call aclose() before re-iterating"
            )
        self._gen = self._run()
        return self._gen

    async def aclose(self) -> None:
        gen = self._gen
        self._gen = None  # Clear first to ensure idempotency even on exception
        if gen is not None:
            try:
                await gen.aclose()
            except Exception:
                # Generator may be in a complex state during teardown.
                # Suppressing here prevents masking the original error
                # that triggered the finally block.
                print(
                    "[argus] warning: exception during generator teardown (suppressed)",
                    file=sys.stderr,
                )

    async def _run(self) -> AsyncIterator[CrawlResult]:
        seed_normalized = normalize_url(self._config.seed_url, base=None)
        assert seed_normalized is not None, f"seed_url not normalizable: {self._config.seed_url!r}"
        frontier: collections.deque[tuple[str, int, str | None]] = collections.deque()
        visited: set[str] = {seed_normalized}
        frontier.append((seed_normalized, 0, None))

        yielded_count = 0 

        async with BrowserManager(self._config) as mgr:
            page = await mgr.new_page()
            seed_ok = await mgr.goto(page, seed_normalized)
            if seed_ok:
                effective_url = page.url  # RAW — keep fragments/query
                parsed = urlparse(effective_url)
                if parsed.scheme and parsed.scheme not in ("http", "https", "about"):
                    raise SeedRedirectError(
                        f"seed URL redirected to unsupported scheme: "
                        f"{parsed.scheme}: ({effective_url})"
                    )
                if parsed.hostname is not None:
                    seed_host = _canonical_host(self._config.seed_url)
                    eff_host = _canonical_host(effective_url)
                    if eff_host and eff_host != seed_host:
                        self._scope = ScopeFilter(parsed.hostname)
                        effective_norm = normalize_url(effective_url, base=None)
                        assert (
                            effective_norm is not None
                        ), f"post-redirect URL not normalizable: {effective_url!r}"
                        visited.discard(seed_normalized)
                        visited.add(effective_norm)
                        frontier.clear()
                        frontier.append((effective_norm, 0, None))
                        self._seed_url_effective = effective_url
                        self._scope_rebased = True
                        print(
                            f"[argus] seed redirect detected: "
                            f"{self._config.seed_url} → {effective_url}",
                            file=sys.stderr,
                        )
                        print(
                            f"[argus] scope rebased to {eff_host}",
                            file=sys.stderr,
                        )
                    else:
                        # Same canonical host but URL may still differ (path,
                        # http→https, www-symmetry, case). Record for metadata.
                        self._seed_url_effective = effective_url

            while frontier:
                if yielded_count >= MAX_PAGES_DEFAULT:
                    self.hit_max_pages = True  # Phase 7 Open Q1
                    print(
                        f"[argus] WARNING: hit MAX_PAGES_DEFAULT={MAX_PAGES_DEFAULT}; "
                        f"stopping crawl (frontier had {len(frontier)} URLs remaining)",
                        file=sys.stderr,
                    )
                    break

                url, depth, found_at = frontier.popleft()

                try:
                    proc = await process_page(page, url, self._scope)
                except PlaywrightError as e:
                    proc = ProcessResult(
                        final_url=url,
                        status=None,
                        links=[],
                        error=type(e).__name__,
                    )

                page_title: str | None = None
                if proc.error is None:
                    try:
                        page_title = await page.title()
                    except PlaywrightError:
                        # Title extraction is best-effort; never fail the crawl
                        # over a missing <title>. Treat as None.
                        page_title = None

                auth_state_for_this_page = "authenticated" if self._auth_active else "anonymous"
                if self._config.auth_detect and self._reporter is not None and proc.error is None:
                    has_password, has_login_button = await probe_auth_dom(page)
                    path_hint = path_hints_login(page.url)

                    signal = classify(
                        proc.status,
                        page.url,
                        has_password,
                        has_login_button=has_login_button,
                        path_hint=path_hint,
                    )
                    signal_label = self._describe_signal(
                        proc.status, page.url, has_password, has_login_button, path_hint
                    )

                    if signal is AuthSignal.WALL:
                        self._reporter.add_auth_event(
                            event_type="wall_detected",
                            url=page.url,
                            signal=signal_label,
                        )
                        if self._walls_user_skipped:
                            self._reporter.add_auth_wall(url=url, reason="user_skip")
                            self._reporter.add_auth_event(event_type="wall_skipped", url=url)
                            auth_state_for_this_page = "auth_wall"
                            proc = ProcessResult(
                                final_url=url,
                                status=proc.status,
                                links=proc.links,
                                error="auth_wall",
                            )
                        else:
                            print(
                                f"[argus] authentication wall at {page.url}. "
                                f"Log in in the open browser, then press Enter to "
                                f"resume (timeout {self._config.auth_timeout_s}s, "
                                f"Ctrl+C to mark authenticated section as skipped).",
                                file=sys.stderr,
                            )
                            try:
                                await wait_for_user_resume(self._config.auth_timeout_s)
                                # SUCCESS PATH: re-navigate the wall URL with
                                # the (now-authenticated) BrowserContext.
                                ok = await mgr.goto(page, url)
                                re_proc: ProcessResult | None = None
                                re_signal: AuthSignal = AuthSignal.WALL
                                if ok:
                                    try:
                                        re_proc = await process_page(page, url, self._scope)
                                    except PlaywrightError as e:
                                        re_proc = ProcessResult(
                                            final_url=url,
                                            status=None,
                                            links=[],
                                            error=type(e).__name__,
                                        )
                                    re_password, re_login_button = await probe_auth_dom(page)
                                    re_path_hint = path_hints_login(page.url)
                                    re_signal = classify(
                                        re_proc.status,
                                        page.url,
                                        re_password,
                                        has_login_button=re_login_button,
                                        path_hint=re_path_hint,
                                    )

                                if re_signal is not AuthSignal.WALL and re_proc is not None:
                                    self._auth_active = True
                                    self._authenticated_from = url
                                    self._reporter.set_auth_required(authenticated_from=url)
                                    self._reporter.add_auth_event(
                                        event_type="human_resumed", url=url
                                    )
                                    proc = re_proc
                                    if proc.error is None:
                                        try:
                                            page_title = await page.title()
                                        except PlaywrightError:
                                            page_title = None
                                    auth_state_for_this_page = "authenticated"
                                else:
                                    self._reporter.add_auth_wall(url=url, reason="still_walled")
                                    self._reporter.add_auth_event(
                                        event_type="wall_skipped", url=url
                                    )
                                    auth_state_for_this_page = "auth_wall"
                                    proc = ProcessResult(
                                        final_url=url,
                                        status=proc.status,
                                        links=proc.links,
                                        error="auth_wall",
                                    )
                            except PauseTimeout:
                                self._walls_user_skipped = True
                                self._reporter.add_auth_wall(url=url, reason="timeout")
                                self._reporter.add_auth_event(event_type="wall_timeout", url=url)
                                auth_state_for_this_page = "auth_wall"
                                proc = ProcessResult(
                                    final_url=url,
                                    status=proc.status,
                                    links=proc.links,
                                    error="auth_wall",
                                )
                            except KeyboardInterrupt:
                                self._walls_user_skipped = True
                                self._reporter.add_auth_wall(url=url, reason="user_skip")
                                self._reporter.add_auth_event(event_type="wall_skipped", url=url)
                                auth_state_for_this_page = "auth_wall"
                                proc = ProcessResult(
                                    final_url=url,
                                    status=proc.status,
                                    links=proc.links,
                                    error="auth_wall",
                                )
                            except asyncio.CancelledError:
                                self._walls_user_skipped = True
                                self._reporter.add_auth_wall(url=url, reason="user_skip")
                                self._reporter.add_auth_event(event_type="wall_skipped", url=url)
                                auth_state_for_this_page = "auth_wall"
                                proc = ProcessResult(
                                    final_url=url,
                                    status=proc.status,
                                    links=proc.links,
                                    error="auth_wall",
                                )
                    elif signal is AuthSignal.LIKELY:
                        self._reporter.add_auth_event(
                            event_type="wall_likely",
                            url=page.url,
                            signal=signal_label,
                        )
                timestamp = datetime.now(UTC).isoformat(timespec="seconds").replace("+00:00", "Z")
                yield CrawlResult(
                    url=url,
                    status_code=proc.status,
                    found_at=found_at,
                    depth=depth,
                    timestamp=timestamp,
                    links_found_count=len(proc.links),
                    page_title=page_title,
                    error=proc.error,
                    auth_state=auth_state_for_this_page,
                )
                yielded_count += 1

                if self._reporter is not None:
                    raw_batch = mgr.snapshot_and_clear_assets()
                    seen_in_batch: set[str] = set()
                    for raw_url, resource_type in raw_batch:
                        norm = normalize_url(raw_url, base=None)
                        if norm is None:
                            continue
                        if norm in seen_in_batch:
                            continue
                        seen_in_batch.add(norm)
                        self._reporter.add_asset(
                            AssetRef(
                                url=norm,
                                resource_type=resource_type,
                                found_at=[url],
                            )
                        )

                if proc.error is not None and proc.error != "auth_wall":
                    continue

                if proc.final_url != url:
                    final_norm = normalize_url(proc.final_url, base=None)
                    if final_norm is not None and self._scope.accepts(final_norm):
                        visited.add(final_norm)

                at_depth_cap = self._config.depth is not None and depth >= self._config.depth

                for href in proc.links:
                    norm = normalize_url(href, base=proc.final_url)
                    if norm is None:
                        continue  # non-http / malformed
                    if norm in visited:
                        continue  # CRAWL-04 dedup
                    if not self._scope.accepts(norm):
                        ext_host = urlparse(norm).hostname
                        if ext_host is None:
                            continue  # malformed; can't host-key
                        if ext_host in self._seen_external_hosts:
                            existing = self._external_queue.get(norm)
                            if existing is not None and url not in existing:
                                existing.append(url)
                            continue
                        if len(self._seen_external_hosts) >= MAX_EXTERNAL_HOSTS_DEFAULT:
                            self._skipped_external_hosts.add(ext_host)
                            continue
                        self._seen_external_hosts.add(ext_host)
                        self._external_queue[norm] = [url]
                        continue
                    if at_depth_cap:
                        continue  # in-scope link at depth cap → no enqueue
                    visited.add(norm)
                    frontier.append((norm, depth + 1, url))

            if self._reporter is not None and yielded_count > 0:
                print(
                    f"[argus] captured {self._reporter.assets_count} unique assets "
                    f"across {self._reporter.total_count} pages",
                    file=sys.stderr,
                )

            if self._reporter is not None and self._external_queue:
                processed = 0
                total = len(self._external_queue)
                with mgr.suspend_asset_capture():
                    for ext_url, found_at_list in list(self._external_queue.items()):
                        ext_host = urlparse(ext_url).hostname
                        if ext_host is None:
                            continue  # unreachable; host-checked at queue time
                        ext_scope = ScopeFilter(ext_host)
                        ext_page = await mgr.new_page()
                        try:
                            try:
                                proc = await process_page(ext_page, ext_url, ext_scope)
                            except PlaywrightError as e:
                                proc = ProcessResult(
                                    final_url=ext_url,
                                    status=None,
                                    links=[],
                                    error=type(e).__name__,
                                )
                            ext_title: str | None = None
                            if proc.error is None:
                                try:
                                    ext_title = await ext_page.title()
                                except PlaywrightError:
                                    ext_title = None
                            self._reporter.add_external(
                                ExternalRef(
                                    url=ext_url,
                                    status_code=proc.status,
                                    page_title=ext_title,
                                    links_found=proc.links,
                                    error=proc.error,
                                    found_at=found_at_list,
                                )
                            )
                            processed += 1
                        finally:
                            try:
                                await ext_page.close()
                            except PlaywrightError:
                                pass
                if self._skipped_external_hosts:
                    self._reporter.set_metadata(
                        external_hosts_skipped=sorted(self._skipped_external_hosts)
                    )
                print(
                    f"[argus] external sub-crawl: {processed}/{total} hosts processed, "
                    f"{len(self._skipped_external_hosts)} skipped at cap",
                    file=sys.stderr,
                )

    async def collect(self) -> list[CrawlResult]:
        """Collect-all convenience: drain the async iterator into a list."""
        return [r async for r in self]


async def crawl(config: CrawlConfig) -> list[CrawlResult]:
    return await CrawlOrchestrator(config).collect()
