"""Browser lifecycle manager for the Argus crawler."""

from __future__ import annotations

from contextlib import AbstractAsyncContextManager, contextmanager

from playwright.async_api import (
    Browser,
    BrowserContext,
    Page,
    Playwright,
    async_playwright,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)

from argus.models import CrawlConfig

__all__ = ["BrowserManager"]


DEFAULT_PAGE_TIMEOUT_MS = 15_000


class BrowserManager(AbstractAsyncContextManager["BrowserManager"]):

    __slots__ = (
        "_config",
        "_page_timeout_ms",
        "_pw",
        "_browser",
        "_context",
        "_asset_buffer",
        "_asset_capture_suspended",
    )

    def __init__(
        self,
        config: CrawlConfig,
        page_timeout_ms: int = DEFAULT_PAGE_TIMEOUT_MS,
    ) -> None:
        assert page_timeout_ms > 0, f"page_timeout_ms must be positive, got {page_timeout_ms!r}"
        self._config = config
        self._page_timeout_ms = page_timeout_ms
        self._pw: Playwright | None = None
        self._browser: Browser | None = None
        self._context: BrowserContext | None = None
        self._asset_buffer: list[tuple[str, str]] = []
        self._asset_capture_suspended: bool = False

    async def __aenter__(self) -> BrowserManager:
        self._pw = await async_playwright().start()
        try:
            self._browser = await self._pw.chromium.launch(headless=False)
            self._context = await self._browser.new_context()
            self._context.on("request", self._on_request)
        except BaseException:
            # Reverse-order cleanup of whatever we managed to build. Each
            # step is guarded so the cleanup itself can't AttributeError.
            try:
                if self._browser is not None:
                    await self._browser.close()
            finally:
                if self._pw is not None:
                    await self._pw.stop()
                self._browser = None
                self._pw = None
            raise
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        try:
            if self._context is not None:
                await self._context.close()
        finally:
            try:
                if self._browser is not None:
                    await self._browser.close()
            finally:
                if self._pw is not None:
                    await self._pw.stop()
                # Reset attrs so a (mistakenly) re-entered instance fails
                # loudly via assertions in new_page() rather than via
                # AttributeError.
                self._context = None
                self._browser = None
                self._pw = None

    async def new_page(self) -> Page:
        """Allocate a fresh Page (page_timeout_ms = future --timeout, Phase 8)."""
        assert (
            self._context is not None
        ), "BrowserManager not entered — use `async with BrowserManager(config) as mgr:`"
        return await self._context.new_page()

    async def goto(self, page: Page, url: str) -> bool:
        try:
            await page.goto(
                url,
                timeout=self._page_timeout_ms,
                wait_until="domcontentloaded",
            )
            return True
        except PlaywrightTimeoutError:
            return False

    def _on_request(self, request) -> None:
        try:
            if self._asset_capture_suspended:
                return
            if request.resource_type == "document":
                return
            self._asset_buffer.append((request.url, request.resource_type))
        except Exception:  # noqa: BLE001 — defensive event-loop guard, NEVER BaseException
            # Silent drop. Logging here would spam stderr on every event.
            # If diagnostics are ever needed, add a debug counter and emit once
            # at finalize; do NOT log per-event.
            pass

    def snapshot_and_clear_assets(self) -> list[tuple[str, str]]:
        snapshot = self._asset_buffer
        self._asset_buffer = []
        return snapshot

    @contextmanager
    def suspend_asset_capture(self):
        self._asset_capture_suspended = True
        try:
            yield
        finally:
            self._asset_capture_suspended = False
