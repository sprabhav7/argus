from __future__ import annotations
from dataclasses import dataclass
from playwright.async_api import (
    Error as PlaywrightError,
)
from playwright.async_api import (
    Page,
    Response,
)
from playwright.async_api import (
    TimeoutError as PlaywrightTimeoutError,
)
from argus.scope import ScopeFilter

__all__ = ["process_page", "ProcessResult", "probe_auth_dom"]

NETWORKIDLE_CAP_MS = 5_000
DEFAULT_PAGE_TIMEOUT_MS = 15_000


@dataclass(frozen=True)
class ProcessResult:
    final_url: str
    status: int | None
    links: list[str]
    error: str | None


async def process_page(
    page: Page,
    url: str,
    scope: ScopeFilter,
) -> ProcessResult:
    assert page is not None, "page must not be None"
    assert isinstance(url, str) and url.strip(), f"url must be a non-empty string, got {url!r}"
    assert scope is not None, "scope must not be None"
    try:
        response: Response | None = await page.goto(
            url,
            timeout=DEFAULT_PAGE_TIMEOUT_MS,
            wait_until="domcontentloaded",
        )
    except PlaywrightTimeoutError:
        return ProcessResult(final_url=url, status=None, links=[], error="timeout")
    except PlaywrightError as e:
        return ProcessResult(final_url=url, status=None, links=[], error=type(e).__name__)

    try:
        await page.wait_for_load_state("networkidle", timeout=NETWORKIDLE_CAP_MS)
    except PlaywrightTimeoutError:
        pass
    # AttributeError on a real bug.
    status = getattr(response, "status", None)
    if not scope.accepts(page.url):
        return ProcessResult(
            final_url=page.url,
            status=status,
            links=[],
            error="redirected_offsite",
        )

    # Guard against "Execution context destroyed" during navigation (RESEARCH Pitfall 3)
    try:
        links = await _extract_links(page)
    except PlaywrightError as e:
        return ProcessResult(
            final_url=page.url,
            status=status,
            links=[],
            error=type(e).__name__,
        )

    return ProcessResult(
        final_url=page.url,
        status=status,
        links=links,
        error=None,
    )


async def probe_auth_dom(page: Page) -> tuple[bool, bool]:
    try:
        has_password = await page.locator('input[type="password"]').count() > 0
    except (PlaywrightError, AttributeError, TypeError):
        has_password = False
    try:
        has_login_button = (
            await page.locator(
                'button:has-text("Sign in"), button:has-text("Log in"), '
                'a:has-text("Sign in"), a:has-text("Log in")'
            ).count()
            > 0
        )
    except (PlaywrightError, AttributeError, TypeError):
        has_login_button = False
    return has_password, has_login_button


async def _extract_links(page: Page) -> list[str]:
    return await page.eval_on_selector_all(
        "a[href]",
        "els => els.map(e => e.href)",
    )
