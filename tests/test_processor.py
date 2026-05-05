
from __future__ import annotations

import dataclasses
import inspect
import typing
from unittest.mock import AsyncMock, MagicMock, PropertyMock

import pytest
from playwright.async_api import Error as PlaywrightError
from playwright.async_api import TimeoutError as PlaywrightTimeoutError

import argus.processor

from argus.processor import (
    ProcessResult,
    _extract_links,
    process_page,
)
from argus.scope import ScopeFilter


def test_public_api_exports() -> None:
    assert callable(process_page)
    assert ProcessResult is not None
    assert hasattr(argus.processor, "__all__")
    exported = set(argus.processor.__all__)
    assert {"process_page", "ProcessResult"}.issubset(exported)


def test_process_result_shape() -> None:
    assert dataclasses.is_dataclass(ProcessResult)

    field_names = tuple(f.name for f in dataclasses.fields(ProcessResult))
    assert field_names == ("final_url", "status", "links", "error")

    instance = ProcessResult(final_url="https://example.com", status=200, links=[], error=None)
    with pytest.raises(dataclasses.FrozenInstanceError):
        instance.links = ["foo"]

    hints = typing.get_type_hints(ProcessResult)
    assert hints["final_url"] is str
    assert hints["status"] == (int | None)
    assert hints["links"] == list[str]
    assert hints["error"] == (str | None)


def test_process_result_constructible_positional_and_keyword() -> None:
    pos = ProcessResult("u", 200, [], None)
    kw = ProcessResult(final_url="u", status=200, links=[], error=None)
    assert pos == kw


def test_process_page_signature() -> None:
    assert inspect.iscoroutinefunction(process_page)
    params = inspect.signature(process_page).parameters
    assert tuple(params.keys()) == ("page", "url", "scope")


async def test_process_page_asserts_page_not_none() -> None:
    scope = ScopeFilter("example.com")
    with pytest.raises(AssertionError, match="page"):
        await process_page(None, "https://example.com", scope)


@pytest.mark.parametrize("bad_url", ["", "   "])
async def test_process_page_asserts_url_nonempty(bad_url: str) -> None:
    scope = ScopeFilter("example.com")
    page = MagicMock()
    with pytest.raises(AssertionError, match="url"):
        await process_page(page, bad_url, scope)


async def test_process_page_asserts_scope_not_none() -> None:
    page = MagicMock()
    with pytest.raises(AssertionError, match="scope"):
        await process_page(page, "https://example.com", None)


def test_no_normalize_url_import() -> None:
    src = inspect.getsource(argus.processor)
    assert "normalize_url" not in src


def test_no_browser_manager_import() -> None:
    src = inspect.getsource(argus.processor)
    assert "BrowserManager" not in src


def test_future_annotations_present() -> None:
    src = inspect.getsource(argus.processor)
    assert "from __future__ import annotations" in src


_UNSET: object = object()


def _make_page(
    *,
    goto_return: object = _UNSET,
    goto_side_effect: BaseException | None = None,
    networkidle_side_effect: BaseException | None = None,
    final_url: str = "https://example.com/landing",
) -> MagicMock:
    page = MagicMock()
    if goto_side_effect is not None:
        page.goto = AsyncMock(side_effect=goto_side_effect)
    else:
        if goto_return is _UNSET:
            goto_return = MagicMock(status=200)
        page.goto = AsyncMock(return_value=goto_return)
    if networkidle_side_effect is not None:
        page.wait_for_load_state = AsyncMock(side_effect=networkidle_side_effect)
    else:
        page.wait_for_load_state = AsyncMock(return_value=None)
    page.eval_on_selector_all = AsyncMock(return_value=[])
    type(page).url = PropertyMock(return_value=final_url)
    return page


def _make_scope(accepts: bool = True) -> MagicMock:
    scope = MagicMock(spec=ScopeFilter)
    scope.accepts = MagicMock(return_value=accepts)
    return scope


async def test_successful_navigation_returns_status_and_no_error() -> None:
    page = _make_page()
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result == ProcessResult(
        final_url="https://example.com/landing",
        status=200,
        links=[],
        error=None,
    )
    scope.accepts.assert_called_once_with("https://example.com/landing")


async def test_goto_timeout_returns_empty_links() -> None:
    page = _make_page(goto_side_effect=PlaywrightTimeoutError("nav timeout"))
    scope = _make_scope(accepts=True)
    url = "https://example.com/landing"
    result = await process_page(page, url, scope)
    assert result == ProcessResult(final_url=url, status=None, links=[], error="timeout")
    page.wait_for_load_state.assert_not_awaited()
    scope.accepts.assert_not_called()


async def test_goto_net_error_tagged_with_class_name() -> None:
    page = _make_page(goto_side_effect=PlaywrightError("net::ERR_NAME_NOT_RESOLVED"))
    scope = _make_scope(accepts=True)
    url = "https://example.com/landing"
    result = await process_page(page, url, scope)
    assert result == ProcessResult(final_url=url, status=None, links=[], error="Error")
    page.wait_for_load_state.assert_not_awaited()
    scope.accepts.assert_not_called()


async def test_goto_subclass_error_uses_subclass_name() -> None:

    class _FakeNetError(PlaywrightError):
        pass

    page = _make_page(goto_side_effect=_FakeNetError("custom"))
    scope = _make_scope(accepts=True)
    url = "https://example.com/landing"
    result = await process_page(page, url, scope)
    assert result.error == "_FakeNetError"
    assert result.status is None
    assert result.links == []
    assert result.final_url == url


async def test_networkidle_timeout_is_best_effort() -> None:
    page = _make_page(networkidle_side_effect=PlaywrightTimeoutError("networkidle timeout"))
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result == ProcessResult(
        final_url="https://example.com/landing",
        status=200,
        links=[],
        error=None,
    )


async def test_offsite_redirect_tagged() -> None:
    page = _make_page(final_url="https://attacker.example/landing")
    scope = _make_scope(accepts=False)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result == ProcessResult(
        final_url="https://attacker.example/landing",
        status=200,
        links=[],
        error="redirected_offsite",
    )
    scope.accepts.assert_called_once_with("https://attacker.example/landing")
    page.eval_on_selector_all.assert_not_awaited()


async def test_response_none_does_not_crash() -> None:
    page = _make_page(goto_return=None)
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result == ProcessResult(
        final_url="https://example.com/landing",
        status=None,
        links=[],
        error=None,
    )


async def test_keyboard_interrupt_propagates() -> None:
    page = _make_page(goto_side_effect=KeyboardInterrupt())
    scope = _make_scope(accepts=True)
    with pytest.raises(KeyboardInterrupt):
        await process_page(page, "https://example.com/landing", scope)


async def test_base_exception_propagates() -> None:
    page = _make_page(goto_side_effect=SystemExit(1))
    scope = _make_scope(accepts=True)
    with pytest.raises(SystemExit):
        await process_page(page, "https://example.com/landing", scope)


async def test_goto_passes_dcl_wait_until() -> None:
    page = _make_page()
    scope = _make_scope(accepts=True)
    await process_page(page, "https://example.com/landing", scope)
    assert page.goto.await_args.kwargs.get("wait_until") == "domcontentloaded"


async def test_goto_passes_default_timeout() -> None:
    page = _make_page()
    scope = _make_scope(accepts=True)
    await process_page(page, "https://example.com/landing", scope)
    assert page.goto.await_args.kwargs.get("timeout") == 15_000


async def test_networkidle_timeout_is_5000ms() -> None:
    page = _make_page()
    scope = _make_scope(accepts=True)
    await process_page(page, "https://example.com/landing", scope)
    call = page.wait_for_load_state.await_args
    state = call.args[0] if call.args else call.kwargs.get("state")
    assert state == "networkidle"
    assert call.kwargs.get("timeout") == 5000


def test_catch_order_timeout_before_error() -> None:
    src = inspect.getsource(argus.processor)
    t_idx = src.find("except PlaywrightTimeoutError")
    e_idx = src.find("except PlaywrightError")
    assert t_idx >= 0, "PlaywrightTimeoutError catch missing"
    assert e_idx >= 0, "PlaywrightError catch missing"
    assert (
        t_idx < e_idx
    ), f"subclass-first ordering violated: TimeoutError at {t_idx}, Error at {e_idx}"


async def test_extract_links_uses_dom_href_property() -> None:
    page = MagicMock()
    page.eval_on_selector_all = AsyncMock(return_value=[])
    await _extract_links(page)
    page.eval_on_selector_all.assert_awaited_once()
    args = page.eval_on_selector_all.await_args.args
    assert args[0] == "a[href]"
    assert args[1] == "els => els.map(e => e.href)"
    assert len(args) == 2
    assert page.eval_on_selector_all.await_args.kwargs == {}


async def test_extract_links_calls_eval_on_selector_all_once() -> None:
    page = MagicMock()
    page.eval_on_selector_all = AsyncMock(return_value=["https://example.com/a"])
    await _extract_links(page)
    assert page.eval_on_selector_all.await_count == 1


async def test_extract_links_passes_through_results() -> None:
    yielded = ["https://example.com/a", "https://example.com/b"]
    page = MagicMock()
    page.eval_on_selector_all = AsyncMock(return_value=yielded)
    result = await _extract_links(page)
    assert result == yielded
    assert result is yielded


@pytest.mark.parametrize(
    "hrefs",
    [
        [
            "https://example.com/a",
            "https://example.com/a",
            "https://other.example.com/x",
            "mailto:nobody@example.com",
            "https://example.com/b#frag",
        ],
        [],
        ["https://example.com/only-one"],
    ],
)
async def test_links_returned_raw(hrefs: list[str]) -> None:
    page = _make_page()
    page.eval_on_selector_all = AsyncMock(return_value=hrefs)
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result.links == hrefs
    assert result.links is not None
    assert result.error is None
    assert result.status == 200


def test_extraction_only_anchor_href_selector() -> None:
    src = inspect.getsource(argus.processor)
    assert '"a[href]"' in src
    assert "els => els.map(e => e.href)" in src
    assert '"area"' not in src
    assert '"iframe"' not in src
    assert '"frame"' not in src
    assert "link[rel" not in src
    assert src.count("eval_on_selector_all") == 1


async def test_extraction_runs_after_networkidle_wait() -> None:
    parent = MagicMock()
    page = _make_page()
    page.eval_on_selector_all = AsyncMock(return_value=["https://example.com/a"])
    parent.attach_mock(page.goto, "goto")
    parent.attach_mock(page.wait_for_load_state, "wait_for_load_state")
    parent.attach_mock(page.eval_on_selector_all, "eval_on_selector_all")
    scope = _make_scope(accepts=True)
    await process_page(page, "https://example.com/landing", scope)

    names = [c[0] for c in parent.mock_calls]
    assert "goto" in names
    assert "wait_for_load_state" in names
    assert "eval_on_selector_all" in names
    goto_idx = names.index("goto")
    wait_idx = names.index("wait_for_load_state")
    eval_idx = names.index("eval_on_selector_all")
    assert (
        goto_idx < wait_idx < eval_idx
    ), f"call order violated: goto={goto_idx} wait={wait_idx} eval={eval_idx}"


async def test_extraction_error_degrades_gracefully() -> None:
    page = _make_page()
    page.eval_on_selector_all = AsyncMock(
        side_effect=PlaywrightError(
            "Execution context was destroyed, most likely because of a navigation",
        ),
    )
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result == ProcessResult(
        final_url="https://example.com/landing",
        status=200,
        links=[],
        error="Error",
    )


async def test_extraction_error_subclass_name_used() -> None:

    class _FakeExtractError(PlaywrightError):
        pass

    page = _make_page()
    page.eval_on_selector_all = AsyncMock(side_effect=_FakeExtractError("custom"))
    scope = _make_scope(accepts=True)
    result = await process_page(page, "https://example.com/landing", scope)
    assert result.error == "_FakeExtractError"
    assert result.links == []
    assert result.status == 200
    assert result.final_url == "https://example.com/landing"


async def test_extraction_keyboard_interrupt_propagates() -> None:
    page = _make_page()
    page.eval_on_selector_all = AsyncMock(side_effect=KeyboardInterrupt())
    scope = _make_scope(accepts=True)
    with pytest.raises(KeyboardInterrupt):
        await process_page(page, "https://example.com/landing", scope)


async def test_extraction_skipped_on_offsite_redirect() -> None:
    page = _make_page(final_url="https://attacker.example/landing")
    scope = _make_scope(accepts=False)
    await process_page(page, "https://example.com/landing", scope)
    assert page.eval_on_selector_all.await_count == 0


def test_pitfall3_comment_above_extraction_try() -> None:
    src = inspect.getsource(argus.processor)
    assert "Execution context destroyed" in src
    assert "RESEARCH Pitfall 3" in src
    lines = src.splitlines()
    found = False
    for i, line in enumerate(lines[:-1]):
        if "Execution context destroyed" in line and "RESEARCH Pitfall 3" in line:
            next_line = lines[i + 1].strip()
            if next_line.startswith("try:"):
                found = True
                break
    assert found, (
        "Expected a single-line comment containing 'Execution context destroyed' AND "
        "'RESEARCH Pitfall 3' immediately above a `try:` line in argus/processor.py"
    )


@pytest.mark.smoke
async def test_static_links_extracted(local_http_server) -> None:
    from argus.browser import BrowserManager
    from argus.models import CrawlConfig
    from argus.processor import process_page
    from argus.scope import ScopeFilter

    config = CrawlConfig(seed_url=local_http_server, depth=None)
    scope = ScopeFilter.from_config(config)
    async with BrowserManager(config) as mgr:
        page = await mgr.new_page()
        result = await process_page(page, f"{local_http_server}/static", scope)

    assert result.error is None, f"expected success, got error={result.error!r}"
    assert result.status == 200
    assert any(
        "/about" in href for href in result.links
    ), f"CRAWL-03 SC #1: expected '/about' in links; got {result.links!r}"


@pytest.mark.smoke
async def test_spa_links_extracted(local_http_server) -> None:
    from argus.browser import BrowserManager
    from argus.models import CrawlConfig
    from argus.processor import process_page
    from argus.scope import ScopeFilter

    config = CrawlConfig(seed_url=local_http_server, depth=None)
    scope = ScopeFilter.from_config(config)
    async with BrowserManager(config) as mgr:
        page = await mgr.new_page()
        result = await process_page(page, f"{local_http_server}/spa", scope)

    assert result.error is None, f"expected success, got error={result.error!r}"
    assert result.status == 200
    assert any(
        "/spa-injected" in href for href in result.links
    ), f"CRAWL-03 SC #2: expected '/spa-injected' in links; got {result.links!r}"


@pytest.mark.smoke
async def test_spa_wait_actually_fires(local_http_server) -> None:
    from argus.browser import BrowserManager
    from argus.models import CrawlConfig
    from argus.processor import process_page
    from argus.scope import ScopeFilter

    config = CrawlConfig(seed_url=local_http_server, depth=None)
    scope = ScopeFilter.from_config(config)
    async with BrowserManager(config) as mgr:
        page_pre = await mgr.new_page()
        await page_pre.goto(f"{local_http_server}/spa", wait_until="domcontentloaded")
        pre_wait_count = await page_pre.eval_on_selector_all(
            "a[href]",
            "els => els.filter(e => e.href.indexOf('/spa-injected') !== -1).length",
        )
        await page_pre.close()

        page_post = await mgr.new_page()
        result = await process_page(page_post, f"{local_http_server}/spa", scope)

    post_wait_count = sum(1 for h in result.links if "/spa-injected" in h)

    assert pre_wait_count == 0, (
        f"REVIEWS-1 falsifier: expected 0 '/spa-injected' anchors at DCL "
        f"(setTimeout(50ms) hasn't fired yet); got pre_wait_count={pre_wait_count}. "
        f"If this is non-zero, the /spa fixture's timing changed — re-tune "
        f"the conftest setTimeout delay or this test's wait_until strategy."
    )
    assert post_wait_count >= 1, (
        f"REVIEWS-1 falsifier: expected >=1 '/spa-injected' anchor after "
        f"process_page (bounded networkidle should fire); got "
        f"post_wait_count={post_wait_count}, links={result.links!r}. "
        f"If this is 0, the bounded networkidle wait is broken — D-01/D-02 "
        f"contract violated."
    )
    assert result.error is None, f"expected success, got error={result.error!r}"


@pytest.mark.smoke
async def test_offsite_redirect_smoke(local_http_server) -> None:
    from argus.browser import BrowserManager
    from argus.models import CrawlConfig
    from argus.processor import process_page
    from argus.scope import ScopeFilter

    config = CrawlConfig(seed_url=local_http_server, depth=None)
    scope = ScopeFilter.from_config(config)
    async with BrowserManager(config) as mgr:
        page = await mgr.new_page()
        result = await process_page(page, f"{local_http_server}/redirect/out", scope)

    assert (
        result.error == "redirected_offsite"
    ), f"expected redirected_offsite, got error={result.error!r}, url={result.final_url!r}"
    assert result.links == [], f"expected [] on offsite, got {result.links!r}"
    assert (
        "127.0.0.1" not in result.final_url
    ), f"expected post-redirect URL to differ from seed host; got {result.final_url!r}"


@pytest.mark.smoke
async def test_mixed_case_host_redirect_observed(local_http_server) -> None:
    from urllib.parse import urlparse

    from argus.browser import BrowserManager
    from argus.models import CrawlConfig
    from argus.processor import process_page
    from argus.scope import ScopeFilter

    config = CrawlConfig(seed_url=local_http_server, depth=None)
    scope = ScopeFilter.from_config(config)
    async with BrowserManager(config) as mgr:
        page = await mgr.new_page()
        result = await process_page(page, f"{local_http_server}/redirect/mixed-case", scope)

    assert result.error == "redirected_offsite", (
        f"expected redirected_offsite on mixed-case offsite redirect; "
        f"got error={result.error!r}, url={result.final_url!r}"
    )
    host = urlparse(result.final_url).hostname
    assert host is not None, f"page.url has no parseable host: {result.final_url!r}"
    assert host == host.lower(), (
        f"D-07: page.url host should be lowercased by Chromium on mixed-case "
        f"redirect Location; got {host!r} — apply defensive normalize_url wrap "
        f"(CONTEXT D-07 escape hatch)"
    )


class TestProbeAuthDom:

    async def test_password_input_only(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()

        def locator_side_effect(selector: str):
            loc = MagicMock()
            if "password" in selector:
                loc.count = AsyncMock(return_value=1)
            else:
                loc.count = AsyncMock(return_value=0)
            return loc

        page.locator = MagicMock(side_effect=locator_side_effect)
        result = await probe_auth_dom(page)
        assert result == (True, False)

    async def test_login_button_only(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()

        def locator_side_effect(selector: str):
            loc = MagicMock()
            if "password" in selector:
                loc.count = AsyncMock(return_value=0)
            else:
                loc.count = AsyncMock(return_value=2)
            return loc

        page.locator = MagicMock(side_effect=locator_side_effect)
        result = await probe_auth_dom(page)
        assert result == (False, True)

    async def test_both_locators_present(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()
        loc = MagicMock()
        loc.count = AsyncMock(return_value=1)
        page.locator = MagicMock(return_value=loc)
        result = await probe_auth_dom(page)
        assert result == (True, True)

    async def test_neither_locator_present(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()
        loc = MagicMock()
        loc.count = AsyncMock(return_value=0)
        page.locator = MagicMock(return_value=loc)
        result = await probe_auth_dom(page)
        assert result == (False, False)

    async def test_playwright_error_collapses_to_false(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()
        loc = MagicMock()
        loc.count = AsyncMock(side_effect=PlaywrightError("boom"))
        page.locator = MagicMock(return_value=loc)
        result = await probe_auth_dom(page)
        assert result == (False, False)

    async def test_attribute_error_collapses_to_false(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()
        page.locator = MagicMock(side_effect=AttributeError("no locator"))
        result = await probe_auth_dom(page)
        assert result == (False, False)

    async def test_type_error_collapses_to_false(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()
        loc = MagicMock()
        loc.count = AsyncMock(side_effect=TypeError("not awaitable"))
        page.locator = MagicMock(return_value=loc)
        result = await probe_auth_dom(page)
        assert result == (False, False)

    async def test_password_raises_button_succeeds_independent(self) -> None:
        from argus.processor import probe_auth_dom

        page = MagicMock()

        def locator_side_effect(selector: str):
            loc = MagicMock()
            if "password" in selector:
                loc.count = AsyncMock(side_effect=PlaywrightError("password-probe failed"))
            else:
                loc.count = AsyncMock(return_value=1)
            return loc

        page.locator = MagicMock(side_effect=locator_side_effect)
        result = await probe_auth_dom(page)
        assert result == (False, True)

    def test_probe_auth_dom_in_all(self) -> None:
        assert "probe_auth_dom" in argus.processor.__all__
