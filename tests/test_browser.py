from __future__ import annotations
import inspect
from unittest.mock import AsyncMock, MagicMock, patch
import pytest
from playwright.async_api import TimeoutError as PlaywrightTimeoutError
from argus.browser import BrowserManager

async def test_launch_headed(crawl_config, mock_async_playwright) -> None:
    fake_async_pw, parts = mock_async_playwright
    with patch("argus.browser.async_playwright", return_value=fake_async_pw):
        async with BrowserManager(crawl_config):
            pass
    parts["pw"].chromium.launch.assert_awaited_once()
    kwargs = parts["pw"].chromium.launch.await_args.kwargs
    assert kwargs.get("headless") is False, "BROWSER-01: must launch headed"

async def test_launch_does_not_set_chrome_channel(crawl_config, mock_async_playwright) -> None:
    fake_async_pw, parts = mock_async_playwright
    with patch("argus.browser.async_playwright", return_value=fake_async_pw):
        async with BrowserManager(crawl_config):
            pass
    kwargs = parts["pw"].chromium.launch.await_args.kwargs
    assert (
        "channel" not in kwargs
    ), "RESEARCH Anti-Patterns: must not set channel='chrome' — use bundled chromium"

async def test_goto_returns_true_on_success(crawl_config) -> None:
    mgr = BrowserManager(crawl_config, page_timeout_ms=5000)
    page = MagicMock()
    page.goto = AsyncMock(return_value=None)
    result = await mgr.goto(page, "https://example.com")
    assert result is True

async def test_goto_returns_false_on_timeout(crawl_config) -> None:
    mgr = BrowserManager(crawl_config, page_timeout_ms=5000)
    page = MagicMock()
    page.goto = AsyncMock(side_effect=PlaywrightTimeoutError("timeout"))
    result = await mgr.goto(page, "https://example.com/slow")
    assert result is False

async def test_goto_passes_configured_timeout(crawl_config) -> None:
    mgr = BrowserManager(crawl_config, page_timeout_ms=7777)
    page = MagicMock()
    page.goto = AsyncMock(return_value=None)
    await mgr.goto(page, "https://example.com")
    page.goto.assert_awaited_once()
    kwargs = page.goto.await_args.kwargs
    assert kwargs.get("timeout") == 7777

async def test_goto_passes_domcontentloaded_wait_until(crawl_config) -> None:
    mgr = BrowserManager(crawl_config, page_timeout_ms=5000)
    page = MagicMock()
    page.goto = AsyncMock(return_value=None)
    await mgr.goto(page, "https://example.com")
    kwargs = page.goto.await_args.kwargs
    assert kwargs.get("wait_until") == "domcontentloaded"

async def test_context_manager_closes_in_order(crawl_config, mock_async_playwright) -> None:
    fake_async_pw, parts = mock_async_playwright

    parent = MagicMock()
    parent.attach_mock(parts["context"].close, "ctx_close")
    parent.attach_mock(parts["browser"].close, "br_close")
    parent.attach_mock(parts["pw"].stop, "pw_stop")

    with patch("argus.browser.async_playwright", return_value=fake_async_pw):
        async with BrowserManager(crawl_config):
            pass

    parts["context"].close.assert_awaited_once()
    parts["browser"].close.assert_awaited_once()
    parts["pw"].stop.assert_awaited_once()
    call_names = [c[0] for c in parent.mock_calls]
    assert call_names == [
        "ctx_close",
        "br_close",
        "pw_stop",
    ], f"SC#4: teardown must be context -> browser -> playwright; got {call_names}"

async def test_context_manager_closes_even_on_user_exception(
    crawl_config, mock_async_playwright
) -> None:
    fake_async_pw, parts = mock_async_playwright
    with patch("argus.browser.async_playwright", return_value=fake_async_pw):
        with pytest.raises(RuntimeError, match="user error"):
            async with BrowserManager(crawl_config):
                raise RuntimeError("user error")
    parts["context"].close.assert_awaited_once()
    parts["browser"].close.assert_awaited_once()
    parts["pw"].stop.assert_awaited_once()

async def test_aexit_handles_partial_aenter_failure(crawl_config) -> None:
    fake_pw = MagicMock()
    fake_pw.chromium.launch = AsyncMock(side_effect=RuntimeError("launch failed"))
    fake_pw.stop = AsyncMock()
    fake_async_pw = MagicMock()
    fake_async_pw.start = AsyncMock(return_value=fake_pw)

    with patch("argus.browser.async_playwright", return_value=fake_async_pw):
        with pytest.raises(RuntimeError, match="launch failed"):
            async with BrowserManager(crawl_config):
                pass
    fake_pw.stop.assert_awaited_once()

def test_init_rejects_zero_or_negative_timeout(crawl_config) -> None:
    with pytest.raises(AssertionError):
        BrowserManager(crawl_config, page_timeout_ms=0)
    with pytest.raises(AssertionError):
        BrowserManager(crawl_config, page_timeout_ms=-1)

def test_no_custom_sigint_handler_installed() -> None:
    import argus.browser

    source = inspect.getsource(argus.browser)
    assert "import signal" not in source
    assert "from signal" not in source
    assert "signal.signal(" not in source

async def test_new_page_before_aenter_raises(crawl_config) -> None:
    mgr = BrowserManager(crawl_config)
    with pytest.raises(AssertionError):
        await mgr.new_page()

class TestAssetListener:

    def test_request_resource_type_is_str(self) -> None:
        req = MagicMock()
        req.resource_type = "image"
        req.url = "https://x/img.png"
        assert isinstance(req.resource_type, str)

    def test_on_request_appends_to_buffer(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        req = MagicMock()
        req.resource_type = "script"
        req.url = "https://cdn/x.js"
        mgr._on_request(req)
        assert mgr._asset_buffer == [("https://cdn/x.js", "script")]

    def test_on_request_filters_document(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        req = MagicMock()
        req.resource_type = "document"
        req.url = "https://example.com/page"
        mgr._on_request(req)
        assert mgr._asset_buffer == []

    def test_on_request_swallows_handler_exception(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)

        class _BrokenReq:
            @property
            def resource_type(self):
                return "script"

            @property
            def url(self):
                raise RuntimeError("broken mock")

        mgr._on_request(_BrokenReq())
        assert mgr._asset_buffer == []

    def test_snapshot_and_clear_returns_then_empties(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        mgr._asset_buffer = [("a", "script"), ("b", "image")]
        first = mgr.snapshot_and_clear_assets()
        assert first == [("a", "script"), ("b", "image")]
        second = mgr.snapshot_and_clear_assets()
        assert second == []

    async def test_aenter_attaches_request_listener(
        self, crawl_config, mock_async_playwright
    ) -> None:
        from unittest.mock import call

        fake_async_pw, parts = mock_async_playwright
        with patch("argus.browser.async_playwright", return_value=fake_async_pw):
            async with BrowserManager(crawl_config) as mgr:
                parts["context"].on.assert_called_with("request", mgr._on_request)
                assert call("request", mgr._on_request) in parts["context"].on.call_args_list


class TestAssetListenerSuspend:

    def test_suspend_flag_initially_false(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        assert mgr._asset_capture_suspended is False

    def test_on_request_short_circuits_when_suspended(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        mgr._asset_capture_suspended = True
        req = MagicMock()
        req.resource_type = "script"
        req.url = "https://cdn.example.invalid/x.js"
        mgr._on_request(req)
        assert mgr._asset_buffer == []

    def test_suspend_context_manager_toggles_flag(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        assert mgr._asset_capture_suspended is False
        with mgr.suspend_asset_capture():
            assert mgr._asset_capture_suspended is True
        assert mgr._asset_capture_suspended is False

    def test_resume_on_exception(self, crawl_config) -> None:
        mgr = BrowserManager(crawl_config)
        with pytest.raises(RuntimeError, match="boom"):
            with mgr.suspend_asset_capture():
                raise RuntimeError("boom")
        assert mgr._asset_capture_suspended is False
