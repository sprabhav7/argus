
from __future__ import annotations

import inspect
from unittest.mock import AsyncMock, MagicMock

import pytest

import argus.crawler
from argus.crawler import CrawlOrchestrator, crawl
from argus.models import CrawlConfig, CrawlResult
from argus.processor import ProcessResult


def _stub_browser_manager(asset_batches: list[list[tuple[str, str]]] | None = None):
    fake_page = MagicMock()
    fake_page.title = AsyncMock(return_value="")
    fake_page.url = "about:blank"
    fake_mgr = AsyncMock()
    fake_mgr.new_page = AsyncMock(return_value=fake_page)
    fake_mgr.goto = AsyncMock(return_value=True)
    if asset_batches is None:
        fake_mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
    else:
        fake_mgr.snapshot_and_clear_assets = MagicMock(side_effect=list(asset_batches))

    suspend_cm = MagicMock()
    suspend_cm.__enter__ = MagicMock(return_value=None)
    suspend_cm.__exit__ = MagicMock(return_value=False)
    fake_mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
    fake_mgr.new_page = AsyncMock(
        side_effect=lambda: AsyncMock(
            title=AsyncMock(return_value=""),
            close=AsyncMock(),
            url="about:blank",
        )
    )

    class _StubBrowserManager:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            return fake_mgr

        async def __aexit__(self, *a):
            return None

    return _StubBrowserManager


def test_public_api_exports() -> None:
    assert callable(crawl)
    assert CrawlOrchestrator is not None
    assert hasattr(argus.crawler, "__all__")
    exported = set(argus.crawler.__all__)
    assert {"CrawlOrchestrator", "crawl"}.issubset(exported)


def test_no_direct_playwright_imports() -> None:
    src = inspect.getsource(argus.crawler)
    assert "import Browser," not in src and not src.endswith(
        "import Browser\n"
    ), "argus.crawler must not import Browser directly — use BrowserManager"
    for line in src.splitlines():
        stripped = line.strip()
        if stripped.startswith(("import ", "from ")) and "BrowserManager" not in stripped:
            assert " Browser " not in (
                stripped + " "
            ), f"argus.crawler must not import Browser directly — got {stripped!r}"
            assert (
                " BrowserContext" not in stripped
            ), f"argus.crawler must not import BrowserContext directly — got {stripped!r}"
            assert (
                " Playwright " not in (stripped + " ") and " Playwright," not in stripped
            ), f"argus.crawler must not import Playwright directly — got {stripped!r}"
    assert "async_playwright" not in src


def test_future_annotations_present() -> None:
    src = inspect.getsource(argus.crawler)
    assert "from __future__ import annotations" in src


SEED = "https://example.com/"


async def test_seed_only_crawl_yields_one_result(monkeypatch) -> None:
    script = {SEED: ProcessResult(SEED, 200, [], None)}

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=SEED, depth=None))
    assert len(results) == 1
    r = results[0]
    assert r.url == SEED
    assert r.depth == 0
    assert r.found_at is None
    assert r.error is None


async def test_linear_chain_crawled_exhaustively(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [C], None),
        C: ProcessResult(C, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert len(results) == 3
    urls = [r.url for r in results]
    assert urls == [A, B, C]
    by_url = {r.url: r for r in results}
    assert by_url[C].depth == 2
    assert by_url[C].found_at == B


async def test_diamond_dedup(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    D = "https://example.com/d"
    script = {
        A: ProcessResult(A, 200, [B, C], None),
        B: ProcessResult(B, 200, [D], None),
        C: ProcessResult(C, 200, [D], None),
        D: ProcessResult(D, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert sum(1 for r in results if r.url == D) == 1


async def test_depth_zero_only_seed_crawled(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=0))
    assert len(results) == 1
    assert results[0].url == A


async def test_depth_one_excludes_grandchildren(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [C], None),
        C: ProcessResult(C, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=1))
    urls = {r.url for r in results}
    assert A in urls
    assert B in urls
    assert C not in urls
    assert not any(r.url == C for r in results)


async def test_depth_none_unlimited(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    D = "https://example.com/d"
    script = {
        A: ProcessResult(A, 200, [B, C], None),
        B: ProcessResult(B, 200, [D], None),
        C: ProcessResult(C, 200, [], None),
        D: ProcessResult(D, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert {r.url for r in results} == {A, B, C, D}


async def test_offsite_link_silently_skipped(monkeypatch) -> None:
    A = SEED
    OFFSITE = "https://other-site.com/x"
    script = {A: ProcessResult(A, 200, [OFFSITE], None)}

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert len(results) == 1
    assert results[0].url == A
    assert not any(r.url == OFFSITE for r in results)
    assert all(r.error is None for r in results)


async def test_self_link_no_infinite_loop(monkeypatch) -> None:
    A = SEED
    script = {A: ProcessResult(A, 200, [A], None)}

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    import asyncio

    results = await asyncio.wait_for(crawl(CrawlConfig(seed_url=A, depth=None)), timeout=1.0)
    assert len(results) == 1
    assert results[0].url == A


async def test_multi_parent_first_discoverer_wins(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    script = {
        A: ProcessResult(A, 200, [C, B], None),
        B: ProcessResult(B, 200, [C], None),
        C: ProcessResult(C, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    c_results = [r for r in results if r.url == C]
    assert len(c_results) == 1
    assert c_results[0].found_at == A


async def test_timeout_error_recorded_loop_continues(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, None, [], "timeout"),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert len(results) == 2
    by_url = {r.url: r for r in results}
    assert by_url[B].error == "timeout"
    assert by_url[B].status_code is None


async def test_redirected_offsite_no_successors(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, None, [], "redirected_offsite"),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert len(results) == 2
    by_url = {r.url: r for r in results}
    assert by_url[B].error == "redirected_offsite"


async def test_dedup_uses_normalized_form(monkeypatch) -> None:
    A = SEED
    X_NORM = "https://example.com/x"
    script = {
        A: ProcessResult(
            A,
            200,
            ["https://example.com/x#frag", "https://example.com/x"],
            None,
        ),
        X_NORM: ProcessResult(X_NORM, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert sum(1 for r in results if r.url == X_NORM) == 1


async def test_relative_href_resolved_against_final_url(monkeypatch) -> None:
    seed = "https://example.com/sub/"
    seed_norm = "https://example.com/sub"
    expected = "https://example.com/sub/about"
    script = {
        seed_norm: ProcessResult(
            final_url="https://example.com/sub/", status=200, links=["./about"], error=None
        ),
        expected: ProcessResult(expected, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=seed, depth=None))
    assert any(r.url == expected for r in results), [r.url for r in results]


async def test_post_redirect_target_added_to_visited(monkeypatch) -> None:
    A = "https://example.com/a"
    B = "https://example.com/b"
    C = "https://example.com/c"
    script = {
        A: ProcessResult(final_url=B, status=200, links=[C], error=None),
        C: ProcessResult(final_url=C, status=200, links=[B], error=None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    assert not any(r.url == B for r in results), [r.url for r in results]
    assert any(r.url == A for r in results)
    assert any(r.url == C for r in results)


async def test_seed_depth_zero_child_depth_one(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    by_url = {r.url: r for r in results}
    assert by_url[A].depth == 0
    assert by_url[B].depth == 1


async def test_found_at_chain(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    results = await crawl(CrawlConfig(seed_url=A, depth=None))
    by_url = {r.url: r for r in results}
    assert by_url[A].found_at is None
    assert by_url[B].found_at == A


async def test_crawl_function_equivalent_to_collect(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    config = CrawlConfig(seed_url=A, depth=None)
    via_func = await crawl(config)
    via_class = await CrawlOrchestrator(config).collect()
    assert [r.url for r in via_func] == [r.url for r in via_class]
    assert len(via_func) == len(via_class) == 2


async def test_async_iterator_yields_incrementally(monkeypatch) -> None:
    A = SEED
    B = "https://example.com/b"
    C = "https://example.com/c"
    script = {
        A: ProcessResult(A, 200, [B], None),
        B: ProcessResult(B, 200, [C], None),
        C: ProcessResult(C, 200, [], None),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    received: list[CrawlResult] = []
    async for r in CrawlOrchestrator(CrawlConfig(seed_url=A, depth=None)):
        received.append(r)
    assert len(received) == 3
    assert received[0].url == A
    assert received[1].url == B
    assert received[2].url == C


async def test_keyboard_interrupt_propagates(monkeypatch) -> None:
    call_count = {"n": 0}
    fake_exit = AsyncMock(return_value=None)

    class _SpyBrowserManager:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            inner = AsyncMock()
            page_mock = MagicMock()
            page_mock.title = AsyncMock(return_value="")
            page_mock.url = "about:blank"
            inner.new_page = AsyncMock(return_value=page_mock)
            inner.goto = AsyncMock(return_value=True)
            return inner

        async def __aexit__(self, *a):
            await fake_exit(*a)
            return None

    async def fake_process_page(page, url, scope):
        call_count["n"] += 1
        if call_count["n"] == 2:
            raise KeyboardInterrupt()
        return ProcessResult(url, 200, ["https://example.com/next"], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _SpyBrowserManager)

    with pytest.raises(KeyboardInterrupt):
        await crawl(CrawlConfig(seed_url=SEED, depth=None))
    assert fake_exit.await_count == 1


async def test_orchestrator_asserts_config_not_none() -> None:
    with pytest.raises(AssertionError, match="config"):
        CrawlOrchestrator(None)


async def test_page_title_populated_on_success(monkeypatch) -> None:
    seed = SEED
    err_url = "https://example.com/broken"
    script = {
        seed: ProcessResult(seed, 200, [err_url], None),
        err_url: ProcessResult(err_url, None, [], "timeout"),
    }

    async def fake_process_page(page, url, scope):
        return script[url]

    class _TitleBM:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            inner = AsyncMock()
            page_mock = MagicMock()
            page_mock.title = AsyncMock(return_value="Hello")
            page_mock.url = "about:blank"
            inner.new_page = AsyncMock(return_value=page_mock)
            inner.goto = AsyncMock(return_value=True)
            return inner

        async def __aexit__(self, *a):
            return None

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _TitleBM)

    results = await crawl(CrawlConfig(seed_url=seed, depth=None))
    by_url = {r.url: r for r in results}
    assert by_url[seed].page_title == "Hello"
    assert by_url[err_url].page_title is None


async def test_max_pages_default_cap_stops_crawl(monkeypatch, capsys) -> None:
    from argus.crawler import MAX_PAGES_DEFAULT

    seed = SEED
    leaves = [f"https://example.com/p{i}" for i in range(MAX_PAGES_DEFAULT + 500)]
    script: dict[str, ProcessResult] = {seed: ProcessResult(seed, 200, leaves, None)}
    for u in leaves:
        script[u] = ProcessResult(u, 200, [], None)

    async def fake_process_page(page, url, scope):
        return script[url]

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    orch = CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=None))
    results = await orch.collect()
    assert len(results) == MAX_PAGES_DEFAULT
    assert orch.hit_max_pages is True
    captured = capsys.readouterr()
    assert "MAX_PAGES_DEFAULT" in captured.err or "max_pages" in captured.err.lower()


async def test_hit_max_pages_default_false(monkeypatch) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

    orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=0))
    assert orch.hit_max_pages is False
    await orch.collect()
    assert orch.hit_max_pages is False


def _stub_browser_manager_with_page_url(post_goto_url: str, goto_ok: bool = True):
    fake_page = MagicMock()
    fake_page.title = AsyncMock(return_value="")
    fake_page.url = post_goto_url
    fake_mgr = AsyncMock()
    fake_mgr.new_page = AsyncMock(return_value=fake_page)
    fake_mgr.goto = AsyncMock(return_value=goto_ok)

    class _StubBrowserManager:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            return fake_mgr

        async def __aexit__(self, *a):
            return None

    return _StubBrowserManager


def test_canonical_host_helper_strips_www_and_lowercases() -> None:
    from argus.crawler import _canonical_host

    assert _canonical_host("https://Example.COM") == "example.com"
    assert _canonical_host("https://www.example.com/x") == "example.com"
    assert _canonical_host("about:blank") == ""
    assert _canonical_host("mailto:foo@bar") == ""


def test_seed_redirect_error_is_exception_subclass() -> None:
    from argus.crawler import SeedRedirectError

    assert issubclass(SeedRedirectError, Exception)
    assert SeedRedirectError.__module__ == "argus.models"


def test_no_typer_import_in_crawler() -> None:
    src = inspect.getsource(argus.crawler)
    assert "import typer" not in src
    assert "from typer" not in src


async def test_no_rebase_when_host_unchanged(monkeypatch, capsys) -> None:
    seed = "https://example.com/"
    script = {"https://example.com": ProcessResult("https://example.com", 200, [], None)}

    async def fake_process_page(page, url, scope):
        return script.get(url, ProcessResult(url, 200, [], None))

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://example.com/landing"),
    )

    orch = CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=0))
    await orch.collect()
    assert orch._scope_rebased is False
    assert orch._seed_url_requested == seed
    captured = capsys.readouterr()
    assert "[argus] seed redirect detected" not in captured.err
    assert "[argus] scope rebased" not in captured.err


async def test_rebase_on_cross_host_redirect(monkeypatch) -> None:
    seed = "https://owasp-juice.shop/"
    effective = "https://juice-shop.github.io/"

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url(effective),
    )

    orch = CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=0))
    await orch.collect()
    assert orch._scope_rebased is True
    assert orch._seed_url_effective == effective
    assert orch._scope.accepts("https://juice-shop.github.io/x") is True
    assert orch._scope.accepts("https://api.juice-shop.github.io/y") is True
    assert orch._scope.accepts("https://owasp-juice.shop/x") is False
    assert orch._scope.accepts("https://other.example/") is False


async def test_rebase_replaces_visited_with_normalized_page_url(monkeypatch) -> None:
    from argus.extractor import normalize_url

    seed = "https://owasp-juice.shop/"
    effective = "https://juice-shop.github.io/#section"
    effective_norm = normalize_url(effective, base=None)
    link_back = "https://juice-shop.github.io"
    script = {
        effective_norm: ProcessResult(effective_norm, 200, [link_back], None),
    }

    async def fake_process_page(page, url, scope):
        return script.get(url, ProcessResult(url, 200, [], None))

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url(effective),
    )

    results = await CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=None)).collect()
    juice_count = sum(1 for r in results if "juice-shop.github.io" in r.url)
    assert juice_count == 1, [r.url for r in results]


async def test_rebase_emits_two_stderr_lines(monkeypatch, capsys) -> None:
    seed = "https://owasp-juice.shop/"
    effective = "https://juice-shop.github.io/"

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url(effective),
    )

    await CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=0)).collect()
    err = capsys.readouterr().err
    assert "[argus] seed redirect detected:" in err
    assert "[argus] scope rebased to " in err
    assert "juice-shop.github.io" in err


async def test_no_rebase_when_apex_to_www(monkeypatch, capsys) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)

    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://www.example.com/"),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url="https://example.com/", depth=0))
    await orch.collect()
    assert orch._scope_rebased is False

    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://example.com/"),
    )
    orch2 = CrawlOrchestrator(CrawlConfig(seed_url="https://www.example.com/", depth=0))
    await orch2.collect()
    assert orch2._scope_rebased is False

    err = capsys.readouterr().err
    assert "[argus] seed redirect detected" not in err


async def test_no_rebase_on_case_only_change(monkeypatch) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://example.com/"),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url="https://Example.COM/", depth=0))
    await orch.collect()
    assert orch._scope_rebased is False


async def test_no_rebase_on_http_to_https_upgrade(monkeypatch) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://example.com/"),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url="http://example.com/", depth=0))
    await orch.collect()
    assert orch._scope_rebased is False
    assert orch._seed_url_effective == "https://example.com/"


async def test_no_rebase_when_goto_returns_false(monkeypatch, capsys) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, None, [], "timeout")

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("https://other.example/", goto_ok=False),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url="https://example.com/", depth=0))
    await orch.collect()
    assert orch._scope_rebased is False
    assert orch._seed_url_effective == orch._seed_url_requested
    err = capsys.readouterr().err
    assert "[argus] seed redirect detected" not in err


async def test_no_rebase_when_page_url_is_about_blank(monkeypatch, capsys) -> None:

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url("about:blank"),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url="https://example.com/", depth=0))
    await orch.collect()
    assert orch._scope_rebased is False
    err = capsys.readouterr().err
    assert "[argus] seed redirect detected" not in err


async def test_seed_redirect_error_on_mailto_target(monkeypatch) -> None:
    from argus.crawler import SeedRedirectError

    fake_exit = AsyncMock(return_value=None)

    class _SpyBM:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            inner = AsyncMock()
            page_mock = MagicMock()
            page_mock.title = AsyncMock(return_value="")
            page_mock.url = "mailto:admin@example.com"
            inner.new_page = AsyncMock(return_value=page_mock)
            inner.goto = AsyncMock(return_value=True)
            return inner

        async def __aexit__(self, *a):
            await fake_exit(*a)
            return None

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _SpyBM)

    with pytest.raises(SeedRedirectError) as excinfo:
        await CrawlOrchestrator(CrawlConfig(seed_url="https://example.com/", depth=0)).collect()
    assert "mailto:" in str(excinfo.value)
    assert fake_exit.await_count == 1


async def test_seed_redirect_error_on_app_scheme_target(monkeypatch) -> None:
    from argus.crawler import SeedRedirectError

    class _BM:
        def __init__(self, config):
            pass

        async def __aenter__(self):
            inner = AsyncMock()
            page_mock = MagicMock()
            page_mock.title = AsyncMock(return_value="")
            page_mock.url = "app://launch"
            inner.new_page = AsyncMock(return_value=page_mock)
            inner.goto = AsyncMock(return_value=True)
            return inner

        async def __aexit__(self, *a):
            return None

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr("argus.crawler.BrowserManager", _BM)

    with pytest.raises(SeedRedirectError) as excinfo:
        await CrawlOrchestrator(CrawlConfig(seed_url="https://example.com/", depth=0)).collect()
    assert "app:" in str(excinfo.value)


async def test_multi_hop_redirect_uses_final_host(monkeypatch) -> None:
    seed = "https://a.example/"
    final = "https://c.example/landing"

    async def fake_process_page(page, url, scope):
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url(final),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=0))
    await orch.collect()
    assert orch._scope_rebased is True
    assert orch._scope.accepts("https://c.example/x") is True
    assert orch._scope.accepts("https://a.example/x") is False


def test_default_metadata_attrs_initialised_pre_iter() -> None:
    cfg = CrawlConfig(seed_url="https://example.com/", depth=None)
    orch = CrawlOrchestrator(cfg)
    assert orch._seed_url_requested == cfg.seed_url
    assert orch._seed_url_effective == cfg.seed_url
    assert orch._scope_rebased is False


async def test_seed_url_effective_preserves_raw_query_and_fragment(monkeypatch) -> None:
    from argus.extractor import normalize_url

    seed = "https://127.0.0.1/"
    effective = "https://localhost/landing?ref=foo#section"
    effective_norm = normalize_url(effective, base=None)

    seen_urls: list[str] = []

    async def fake_process_page(page, url, scope):
        seen_urls.append(url)
        return ProcessResult(url, 200, [], None)

    monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
    monkeypatch.setattr(
        "argus.crawler.BrowserManager",
        _stub_browser_manager_with_page_url(effective),
    )
    orch = CrawlOrchestrator(CrawlConfig(seed_url=seed, depth=0))
    await orch.collect()
    assert orch._seed_url_effective == effective
    assert effective_norm in seen_urls
    assert effective not in seen_urls


@pytest.mark.smoke
async def test_small_site_crawl_smoke(local_http_server) -> None:
    from argus.crawler import crawl
    from argus.models import CrawlConfig

    config = CrawlConfig(seed_url=f"{local_http_server}/site-a/index", depth=None)
    results = await crawl(config)

    urls = {r.url for r in results}
    assert any(u.endswith("/site-a/index") for u in urls), urls
    assert any(u.endswith("/site-a/about") for u in urls), urls
    assert any(u.endswith("/site-a/contact") for u in urls), urls
    assert any(u.endswith("/site-a/deep") for u in urls), urls
    assert len(results) == 4, [r.url for r in results]
    assert all(r.error is None for r in results), [r for r in results if r.error]
    assert all(r.status_code == 200 for r in results), [(r.url, r.status_code) for r in results]


@pytest.mark.smoke
async def test_depth_one_excludes_deep_smoke(local_http_server) -> None:
    from argus.crawler import crawl
    from argus.models import CrawlConfig

    config = CrawlConfig(seed_url=f"{local_http_server}/site-a/index", depth=1)
    results = await crawl(config)

    urls = {r.url for r in results}
    assert any(u.endswith("/site-a/index") for u in urls), urls
    assert any(u.endswith("/site-a/about") for u in urls), urls
    assert any(u.endswith("/site-a/contact") for u in urls), urls
    assert not any(
        u.endswith("/site-a/deep") for u in urls
    ), f"/site-a/deep should NOT be crawled at depth=1, got {urls}"
    assert len(results) == 3, [r.url for r in results]


@pytest.mark.smoke
async def test_diamond_dedup_smoke(local_http_server) -> None:
    from argus.crawler import crawl
    from argus.models import CrawlConfig

    config = CrawlConfig(seed_url=f"{local_http_server}/site-a/diamond-parent", depth=None)
    results = await crawl(config)

    urls = [r.url for r in results]

    page3_count = sum(1 for u in urls if u.endswith("/site-a/page3"))
    assert page3_count == 1, (
        f"SC #4 dedup violated: /site-a/page3 appeared {page3_count} times "
        f"in end-to-end diamond crawl. Full result list: {urls}"
    )

    assert any(u.endswith("/site-a/diamond-parent") for u in urls), urls
    assert any(u.endswith("/site-a/page1") for u in urls), urls
    assert any(u.endswith("/site-a/page2") for u in urls), urls
    assert any(u.endswith("/site-a/page3") for u in urls), urls
    assert len(results) == 4, urls

    assert all(r.error is None for r in results), [r for r in results if r.error]
    assert all(r.status_code == 200 for r in results), [(r.url, r.status_code) for r in results]

    page3_result = next(r for r in results if r.url.endswith("/site-a/page3"))
    assert page3_result.found_at is not None, page3_result
    assert page3_result.found_at.endswith("/site-a/page1"), (
        f"BFS first-discoverer violated: page3.found_at={page3_result.found_at!r} "
        f"(expected /site-a/page1 since it appears first in diamond-parent HTML)"
    )


@pytest.mark.smoke
async def test_offsite_link_silently_skipped_smoke(local_http_server) -> None:
    from argus.crawler import crawl
    from argus.models import CrawlConfig

    config = CrawlConfig(seed_url=f"{local_http_server}/site-a/external-link", depth=None)
    results = await crawl(config)

    urls = {r.url for r in results}
    assert len(results) == 1, [r.url for r in results]
    assert any(u.endswith("/site-a/external-link") for u in urls), urls
    assert not any("other.example.com" in u for u in urls), urls
    assert results[0].error is None, results[0]


@pytest.mark.smoke
async def test_seed_redirect_rebase_smoke(local_http_server, capsys) -> None:
    from argus.crawler import CrawlOrchestrator
    from argus.models import CrawlConfig

    config = CrawlConfig(seed_url=f"{local_http_server}/redirect-to-localhost", depth=0)
    orch = CrawlOrchestrator(config)
    results = await orch.collect()

    assert orch._scope_rebased is True
    assert "localhost" in orch._seed_url_effective
    assert "127.0.0.1" in orch._seed_url_requested
    assert len(results) >= 1, [r.url for r in results]
    err = capsys.readouterr().err
    assert "[argus] seed redirect detected:" in err
    assert "[argus] scope rebased to " in err


def _make_drain_reporter(tmp_path):
    from argus.reporter import Reporter

    return Reporter(CrawlConfig(seed_url=SEED, depth=None), output_path=tmp_path / "r.json")


class TestAssetDrain:

    async def test_drain_dedups_within_page_batch(self, monkeypatch, tmp_path) -> None:
        import json

        script = {SEED: ProcessResult(SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        batches = [[("https://cdn/x.js", "script"), ("https://cdn/x.js", "script")]]
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr(
            "argus.crawler.BrowserManager", _stub_browser_manager(asset_batches=batches)
        )

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["count"] == 1
        assert parsed["assets"]["items"][0]["found_at"] == [SEED]

    async def test_drain_uses_normalize_url(self, monkeypatch, tmp_path) -> None:
        import json

        script = {SEED: ProcessResult(SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        batches = [
            [
                ("https://CDN/x.js#frag", "script"),
                ("https://cdn/x.js", "script"),
            ]
        ]
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr(
            "argus.crawler.BrowserManager", _stub_browser_manager(asset_batches=batches)
        )

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["count"] == 1
        surviving = parsed["assets"]["items"][0]["url"]
        assert "cdn" in surviving and "CDN" not in surviving
        assert "#" not in surviving

    async def test_drain_skips_non_http_urls(self, monkeypatch, tmp_path) -> None:
        import json

        script = {SEED: ProcessResult(SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        batches = [
            [
                ("data:text/plain,hi", "fetch"),
                ("javascript:void(0)", "script"),
                ("blob:https://x/y", "fetch"),
                ("https://cdn/keep.js", "script"),
            ]
        ]
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr(
            "argus.crawler.BrowserManager", _stub_browser_manager(asset_batches=batches)
        )

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["count"] == 1
        assert parsed["assets"]["items"][0]["url"].endswith("/keep.js")

    async def test_drain_attributes_found_at_to_current_crawl_url(
        self, monkeypatch, tmp_path
    ) -> None:
        import json

        script = {SEED: ProcessResult(SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        batches = [[("https://cdn/x.js", "script")]]
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr(
            "argus.crawler.BrowserManager", _stub_browser_manager(asset_batches=batches)
        )

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["items"][0]["found_at"] == [SEED]


def _spy_scope_filter_constructions(monkeypatch):
    from argus.scope import ScopeFilter as _Real

    captured: list[str] = []
    real_init = _Real.__init__

    def _spy_init(self, hostname, *args, **kwargs):
        captured.append(hostname)
        real_init(self, hostname, *args, **kwargs)

    monkeypatch.setattr(_Real, "__init__", _spy_init)
    return captured


class TestExternalQueueCollection:

    async def test_external_url_collected(self, monkeypatch, tmp_path) -> None:
        script = {SEED: ProcessResult(SEED, 200, ["https://evil.com/x"], None)}

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert orch._external_queue == {"https://evil.com/x": [SEED]}
        assert orch._seen_external_hosts == {"evil.com"}
        assert orch._skipped_external_hosts == set()

    async def test_external_multi_source_found_at(self, monkeypatch, tmp_path) -> None:
        A = SEED
        B = "https://example.com/b"
        EXT = "https://evil.com/x"
        script = {
            A: ProcessResult(A, 200, [B, EXT], None),
            B: ProcessResult(B, 200, [EXT], None),
        }

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=A, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert orch._external_queue[EXT] == [A, B]


class TestExternalDrain:

    async def test_drain_runs_after_main_loop(self, monkeypatch, tmp_path) -> None:
        EXT = "https://evil.com/x"
        script = {
            SEED: ProcessResult(SEED, 200, [EXT], None),
            EXT: ProcessResult(EXT, 200, [], None),
        }
        call_order: list[str] = []

        async def fake_process_page(page, url, scope):
            call_order.append(url)
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert call_order.index(SEED) < call_order.index(EXT)

    async def test_external_error_recorded_not_dropped(self, monkeypatch, tmp_path) -> None:
        import json

        EXT = "https://evil.com/x"
        script = {
            SEED: ProcessResult(SEED, 200, [EXT], None),
            EXT: ProcessResult(EXT, None, [], "PlaywrightTimeoutError"),
        }

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["count"] == 1
        item = parsed["external"]["items"][0]
        assert item["status_code"] is None
        assert item["page_title"] is None
        assert item["links_found"] == []
        assert item["error"] == "PlaywrightTimeoutError"
        assert item["found_at"] == [SEED]

    async def test_per_external_scope_filter_used(self, monkeypatch, tmp_path) -> None:
        captured = _spy_scope_filter_constructions(monkeypatch)
        E1 = "https://evil.com/x"
        E2 = "https://tracker.net/y"
        script = {SEED: ProcessResult(SEED, 200, [E1, E2], None)}

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert "evil.com" in captured
        assert "tracker.net" in captured

    async def test_external_redirecting_to_main_host_tagged_offsite(
        self, monkeypatch, tmp_path
    ) -> None:
        import json

        EXT = "https://evil.com/x"
        script = {
            SEED: ProcessResult(SEED, 200, [EXT], None),
            EXT: ProcessResult(SEED, None, [], "redirected_offsite"),
        }

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        item = parsed["external"]["items"][0]
        assert item["error"] == "redirected_offsite"
        assert item["status_code"] is None


class TestExternalCap:

    async def test_cap_at_50_hosts(self, monkeypatch, tmp_path) -> None:
        externals = [f"https://evil-{i}.com/x" for i in range(51)]
        script = {SEED: ProcessResult(SEED, 200, externals, None)}

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert len(orch._external_queue) == 50
        assert len(orch._skipped_external_hosts) == 1

    async def test_one_url_per_host(self, monkeypatch, tmp_path) -> None:
        externals = [f"https://evil.com/{p}" for p in ("a", "b", "c", "d", "e")]
        script = {SEED: ProcessResult(SEED, 200, externals, None)}

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        assert len(orch._external_queue) == 1
        assert "https://evil.com/a" in orch._external_queue

    async def test_skipped_hosts_in_metadata(self, monkeypatch, tmp_path) -> None:
        import json

        externals = [f"https://evil-{i}.com/x" for i in range(51)]
        script = {SEED: ProcessResult(SEED, 200, externals, None)}

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for r in orch:
            reporter.on_result(r)
        path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        skipped = parsed["metadata"]["external_hosts_skipped"]
        assert isinstance(skipped, list)
        assert len(skipped) == 1
        assert sorted(skipped) == skipped


class TestExternalSummary:

    async def test_stderr_summary_emitted(self, monkeypatch, tmp_path, capsys) -> None:
        EXT = "https://evil.com/x"
        script = {
            SEED: ProcessResult(SEED, 200, [EXT], None),
            EXT: ProcessResult(EXT, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            return script.get(url, ProcessResult(url, 200, [], None))

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        captured = capsys.readouterr()
        assert "external sub-crawl:" in captured.err

    async def test_stderr_summary_suppressed_when_no_externals(
        self, monkeypatch, tmp_path, capsys
    ) -> None:
        script = {SEED: ProcessResult(SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        reporter = _make_drain_reporter(tmp_path)
        orch = CrawlOrchestrator(CrawlConfig(seed_url=SEED, depth=None), reporter=reporter)
        async for _ in orch:
            pass
        captured = capsys.readouterr()
        assert "external sub-crawl:" not in captured.err


class TestAuthIntegration:

    async def test_kbi_outside_prompt_still_propagates(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:

        async def _raises_kbi(*args, **kwargs):
            raise KeyboardInterrupt

        monkeypatch.setattr("argus.crawler.process_page", _raises_kbi)
        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())

        config = CrawlConfig(
            seed_url=SEED,
            depth=0,
            auth_detect=False,
        )
        orch = CrawlOrchestrator(config)
        with pytest.raises(KeyboardInterrupt):
            async for _ in orch:
                pass

    async def test_crawler_invokes_probe_auth_dom_with_path_hint(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        from unittest.mock import AsyncMock

        from argus.reporter import Reporter

        AUTH_SEED = "https://www.linkedin.com/authwall?session_redirect=foo"
        script = {AUTH_SEED: ProcessResult(AUTH_SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            return script[url]

        probe_calls: list[object] = []

        async def fake_probe_auth_dom(page):
            probe_calls.append(page)
            return (False, True)

        classify_calls: list[dict] = []
        from argus.auth import AuthSignal as _AuthSignal
        from argus.auth import classify as real_classify

        def spy_classify(status_code, page_url, has_password_input, **kwargs):
            classify_calls.append(
                {
                    "status_code": status_code,
                    "page_url": page_url,
                    "has_password_input": has_password_input,
                    **kwargs,
                }
            )
            return real_classify(status_code, page_url, has_password_input, **kwargs)

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe_auth_dom)
        monkeypatch.setattr("argus.crawler.classify", spy_classify)

        from unittest.mock import MagicMock

        fake_page = MagicMock()
        fake_page.title = AsyncMock(return_value="Auth Wall")
        fake_page.url = AUTH_SEED
        fake_mgr_holder: dict = {}

        class _StubBM2:
            def __init__(self, config):
                pass

            async def __aenter__(self):
                fake_mgr = AsyncMock()
                fake_mgr.new_page = AsyncMock(return_value=fake_page)
                fake_mgr.goto = AsyncMock(return_value=True)
                fake_mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
                suspend_cm = MagicMock()
                suspend_cm.__enter__ = MagicMock(return_value=None)
                suspend_cm.__exit__ = MagicMock(return_value=False)
                fake_mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
                fake_mgr_holder["mgr"] = fake_mgr
                return fake_mgr

            async def __aexit__(self, *a):
                return None

        monkeypatch.setattr("argus.crawler.BrowserManager", _StubBM2)

        from argus.auth_pause import PauseTimeout

        async def fake_wait_for_user_resume(timeout_s):
            raise PauseTimeout("test-stub")

        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_wait_for_user_resume)

        config = CrawlConfig(
            seed_url=AUTH_SEED,
            depth=0,
            auth_detect=True,
            auth_timeout_s=1,
        )
        reporter = Reporter(config, output_path=tmp_path / "report.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        async for _ in orch:
            pass

        assert len(probe_calls) == 1, f"expected probe_auth_dom called once, got {len(probe_calls)}"

        assert len(classify_calls) >= 1
        first = classify_calls[0]
        assert first["has_password_input"] is False
        assert first["has_login_button"] is True
        assert first["path_hint"] is True

        assert (
            real_classify(
                first["status_code"],
                first["page_url"],
                first["has_password_input"],
                has_login_button=first["has_login_button"],
                path_hint=first["path_hint"],
            )
            is _AuthSignal.WALL
        )

    async def test_cancelled_error_at_prompt_records_user_skip(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        import asyncio as _asyncio
        from unittest.mock import AsyncMock, MagicMock

        AUTH_SEED = "https://www.example.com/login"
        script = {AUTH_SEED: ProcessResult(AUTH_SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            return (True, False)

        async def fake_cancelled(timeout_s):
            raise _asyncio.CancelledError()

        fake_page = MagicMock()
        fake_page.title = AsyncMock(return_value="Login")
        fake_page.url = AUTH_SEED

        class _StubBM3:
            def __init__(self, config):
                pass

            async def __aenter__(self):
                fake_mgr = AsyncMock()
                fake_mgr.new_page = AsyncMock(return_value=fake_page)
                fake_mgr.goto = AsyncMock(return_value=True)
                fake_mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
                suspend_cm = MagicMock()
                suspend_cm.__enter__ = MagicMock(return_value=None)
                suspend_cm.__exit__ = MagicMock(return_value=False)
                fake_mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
                return fake_mgr

            async def __aexit__(self, *a):
                return None

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_cancelled)
        monkeypatch.setattr("argus.crawler.BrowserManager", _StubBM3)

        reporter = MagicMock()
        reporter.add_auth_wall = MagicMock()
        reporter.add_auth_event = MagicMock()
        reporter.set_auth_required = MagicMock()
        reporter.add_asset = MagicMock()
        reporter.add_external = MagicMock()
        reporter.set_metadata = MagicMock()
        reporter.assets_count = 0
        reporter.total_count = 1

        config = CrawlConfig(
            seed_url=AUTH_SEED,
            depth=0,
            auth_detect=True,
            auth_timeout_s=1,
        )
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = []
        async for r in orch:
            results.append(r)

        wall_calls = [
            c
            for c in reporter.add_auth_wall.call_args_list
            if c.kwargs.get("reason") == "user_skip"
        ]
        assert len(wall_calls) == 1, (
            f"expected one add_auth_wall(reason='user_skip'), got "
            f"{reporter.add_auth_wall.call_args_list}"
        )
        skip_events = [
            c
            for c in reporter.add_auth_event.call_args_list
            if c.kwargs.get("event_type") == "wall_skipped"
        ]
        assert len(skip_events) == 1
        assert len(results) == 1
        assert results[0].auth_state == "auth_wall"

    async def test_keyboardinterrupt_at_prompt_still_records_user_skip(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        from unittest.mock import AsyncMock, MagicMock

        AUTH_SEED = "https://www.example.com/login"
        script = {AUTH_SEED: ProcessResult(AUTH_SEED, 200, [], None)}

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            return (True, False)

        async def fake_kbi(timeout_s):
            raise KeyboardInterrupt

        fake_page = MagicMock()
        fake_page.title = AsyncMock(return_value="Login")
        fake_page.url = AUTH_SEED

        class _StubBM4:
            def __init__(self, config):
                pass

            async def __aenter__(self):
                fake_mgr = AsyncMock()
                fake_mgr.new_page = AsyncMock(return_value=fake_page)
                fake_mgr.goto = AsyncMock(return_value=True)
                fake_mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
                suspend_cm = MagicMock()
                suspend_cm.__enter__ = MagicMock(return_value=None)
                suspend_cm.__exit__ = MagicMock(return_value=False)
                fake_mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
                return fake_mgr

            async def __aexit__(self, *a):
                return None

        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_kbi)
        monkeypatch.setattr("argus.crawler.BrowserManager", _StubBM4)

        reporter = MagicMock()
        reporter.add_auth_wall = MagicMock()
        reporter.add_auth_event = MagicMock()
        reporter.add_asset = MagicMock()
        reporter.assets_count = 0
        reporter.total_count = 1

        config = CrawlConfig(
            seed_url=AUTH_SEED,
            depth=0,
            auth_detect=True,
            auth_timeout_s=1,
        )
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = []
        async for r in orch:
            results.append(r)

        wall_calls = [
            c
            for c in reporter.add_auth_wall.call_args_list
            if c.kwargs.get("reason") == "user_skip"
        ]
        assert len(wall_calls) == 1
        assert len(results) == 1
        assert results[0].auth_state == "auth_wall"


class TestAuthWallChildExpansion:

    @staticmethod
    def _make_stub_bm(page_by_url: dict[str, object]):
        from unittest.mock import AsyncMock, MagicMock

        fake_page = MagicMock()
        fake_page.title = AsyncMock(return_value="")
        fake_page.url = next(iter(page_by_url.keys()))

        async def _goto(p, u):
            p.url = u
            return True

        class _StubBM:
            def __init__(self, config):
                pass

            async def __aenter__(self):
                fake_mgr = AsyncMock()
                fake_mgr.new_page = AsyncMock(return_value=fake_page)
                fake_mgr.goto = AsyncMock(side_effect=_goto)
                fake_mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
                suspend_cm = MagicMock()
                suspend_cm.__enter__ = MagicMock(return_value=None)
                suspend_cm.__exit__ = MagicMock(return_value=False)
                fake_mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
                return fake_mgr

            async def __aexit__(self, *a):
                return None

        return _StubBM, fake_page

    async def test_wall_page_links_count_is_preserved(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:

        from argus.reporter import Reporter

        AUTH_SEED = "https://www.example.com/login"
        CHILD_A = "https://www.example.com/about"
        CHILD_B = "https://www.example.com/jobs"
        CHILD_C = "https://www.example.com/help"

        script = {
            AUTH_SEED: ProcessResult(AUTH_SEED, 200, [CHILD_A, CHILD_B, CHILD_C], None),
            CHILD_A: ProcessResult(CHILD_A, 200, [], None),
            CHILD_B: ProcessResult(CHILD_B, 200, [], None),
            CHILD_C: ProcessResult(CHILD_C, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            if "/login" in page.url:
                return (True, False)
            return (False, False)

        async def fake_timeout(timeout_s):
            from argus.auth_pause import PauseTimeout

            raise PauseTimeout("test")

        StubBM, _fake_page = self._make_stub_bm({AUTH_SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_timeout)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=AUTH_SEED, depth=0, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = [r async for r in orch]

        seed_result = next(r for r in results if r.url == AUTH_SEED)
        assert seed_result.auth_state == "auth_wall"
        assert seed_result.links_found_count == 3, (
            f"D-AUTH-15: walled page must preserve links_found_count, "
            f"got {seed_result.links_found_count}"
        )

    async def test_wall_page_children_are_enqueued(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:

        from argus.reporter import Reporter

        AUTH_SEED = "https://www.example.com/login"
        CHILD_A = "https://www.example.com/about"
        CHILD_B = "https://www.example.com/jobs"

        script = {
            AUTH_SEED: ProcessResult(AUTH_SEED, 200, [CHILD_A, CHILD_B], None),
            CHILD_A: ProcessResult(CHILD_A, 200, [], None),
            CHILD_B: ProcessResult(CHILD_B, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            return (True, False) if "/login" in page.url else (False, False)

        async def fake_timeout(timeout_s):
            from argus.auth_pause import PauseTimeout

            raise PauseTimeout("test")

        StubBM, _ = self._make_stub_bm({AUTH_SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_timeout)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=AUTH_SEED, depth=2, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = [r async for r in orch]

        urls = {r.url for r in results}
        assert AUTH_SEED in urls
        assert CHILD_A in urls, f"D-AUTH-15: wall children must be enqueued; got {urls}"
        assert CHILD_B in urls

    async def test_wall_child_classified_independently(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:

        from argus.reporter import Reporter

        AUTH_SEED = "https://www.example.com/login"
        PUBLIC_CHILD = "https://www.example.com/about"

        script = {
            AUTH_SEED: ProcessResult(AUTH_SEED, 200, [PUBLIC_CHILD], None),
            PUBLIC_CHILD: ProcessResult(PUBLIC_CHILD, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            return (True, False) if "/login" in page.url else (False, False)

        async def fake_timeout(timeout_s):
            from argus.auth_pause import PauseTimeout

            raise PauseTimeout("test")

        StubBM, _ = self._make_stub_bm({AUTH_SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_timeout)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=AUTH_SEED, depth=2, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = [r async for r in orch]

        seed = next(r for r in results if r.url == AUTH_SEED)
        child = next(r for r in results if r.url == PUBLIC_CHILD)
        assert seed.auth_state == "auth_wall"
        assert (
            child.auth_state == "anonymous"
        ), f"child of walled page must classify independently; got {child.auth_state}"

    async def test_user_skip_propagates_to_subsequent_walls(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:
        import asyncio as _asyncio

        from argus.reporter import Reporter

        SEED = "https://www.example.com/login"
        WALL2 = "https://www.example.com/auth"
        CHILD = "https://www.example.com/about"

        script = {
            SEED: ProcessResult(SEED, 200, [WALL2, CHILD], None),
            WALL2: ProcessResult(WALL2, 200, [], None),
            CHILD: ProcessResult(CHILD, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            if "/login" in page.url or "/auth" in page.url:
                return (False, True)
            return (False, False)

        prompt_calls: list[float] = []

        async def fake_cancelled(timeout_s):
            prompt_calls.append(timeout_s)
            raise _asyncio.CancelledError()

        StubBM, _ = self._make_stub_bm({SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_cancelled)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=SEED, depth=2, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = [r async for r in orch]

        assert len(prompt_calls) == 1, f"expected ONE prompt across run; got {len(prompt_calls)}"
        wall_results = [r for r in results if r.auth_state == "auth_wall"]
        assert {r.url for r in wall_results} == {SEED, WALL2}

    async def test_timeout_propagates_to_subsequent_walls(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:

        from argus.auth_pause import PauseTimeout
        from argus.reporter import Reporter

        SEED = "https://www.example.com/login"
        WALL2 = "https://www.example.com/auth"

        script = {
            SEED: ProcessResult(SEED, 200, [WALL2], None),
            WALL2: ProcessResult(WALL2, 200, [], None),
        }

        async def fake_process_page(page, url, scope):
            page.url = url
            return script[url]

        async def fake_probe(page):
            if "/login" in page.url or "/auth" in page.url:
                return (False, True)
            return (False, False)

        prompt_calls: list[float] = []

        async def fake_timeout(timeout_s):
            prompt_calls.append(timeout_s)
            raise PauseTimeout("test")

        StubBM, _ = self._make_stub_bm({SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_timeout)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=SEED, depth=2, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        results = [r async for r in orch]

        assert len(prompt_calls) == 1
        wall_results = [r for r in results if r.auth_state == "auth_wall"]
        assert {r.url for r in wall_results} == {SEED, WALL2}

    async def test_successful_auth_does_not_set_skip_flag(
        self, monkeypatch: pytest.MonkeyPatch, tmp_path
    ) -> None:

        from argus.reporter import Reporter

        SEED = "https://www.example.com/login"
        WALL2 = "https://www.example.com/auth"

        call_counts: dict[str, int] = {}
        seed_first = ProcessResult(SEED, 200, [WALL2], None)
        seed_resumed = ProcessResult(SEED, 200, [WALL2], None)
        wall2_proc = ProcessResult(WALL2, 200, [], None)

        async def fake_process_page(page, url, scope):
            n = call_counts.get(url, 0) + 1
            call_counts[url] = n
            if url == SEED:
                return seed_resumed if n >= 2 else seed_first
            return wall2_proc

        probe_state = {"seed_resumed": False}

        async def fake_probe(page):
            if "/auth" in page.url:
                return (False, True)
            if "/login" in page.url:
                if probe_state["seed_resumed"]:
                    return (False, False)
                probe_state["seed_resumed"] = True
                return (True, False)
            return (False, False)

        prompt_calls: list[float] = []

        async def fake_resume(timeout_s):
            prompt_calls.append(timeout_s)
            return None

        StubBM, _ = self._make_stub_bm({SEED: object()})
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)
        monkeypatch.setattr("argus.crawler.probe_auth_dom", fake_probe)
        monkeypatch.setattr("argus.crawler.wait_for_user_resume", fake_resume)
        monkeypatch.setattr("argus.crawler.BrowserManager", StubBM)

        config = CrawlConfig(seed_url=SEED, depth=2, auth_detect=True, auth_timeout_s=1)
        reporter = Reporter(config, output_path=tmp_path / "r.json")
        orch = CrawlOrchestrator(config, reporter=reporter)
        _results = [r async for r in orch]

        assert len(prompt_calls) == 2, (
            f"successful auth must NOT set skip flag; expected 2 prompts, "
            f"got {len(prompt_calls)}"
        )
        assert getattr(orch, "_walls_user_skipped", False) is False


class TestExplicitAclose:

    async def test_explicit_aclose_triggers_browser_teardown(self, monkeypatch) -> None:
        aexit_calls: list[tuple] = []

        class _StubBM:
            def __init__(self, config):
                pass

            async def __aenter__(self):
                fake_page = MagicMock()
                fake_page.title = AsyncMock(return_value="")
                fake_page.url = "about:blank"
                mgr = AsyncMock()
                mgr.new_page = AsyncMock(return_value=fake_page)
                mgr.goto = AsyncMock(return_value=True)
                mgr.snapshot_and_clear_assets = MagicMock(return_value=[])
                suspend_cm = MagicMock()
                suspend_cm.__enter__ = MagicMock(return_value=None)
                suspend_cm.__exit__ = MagicMock(return_value=False)
                mgr.suspend_asset_capture = MagicMock(return_value=suspend_cm)
                return mgr

            async def __aexit__(self, *a):
                aexit_calls.append(a)
                return None

        seed = "http://localhost:9999/"

        async def fake_process_page(page, url, scope):
            return ProcessResult(url, 200, ["http://localhost:9999/a"], None)

        monkeypatch.setattr("argus.crawler.BrowserManager", _StubBM)
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)

        config = CrawlConfig(seed_url=seed, depth=1)
        orch = CrawlOrchestrator(config)
        ait = orch.__aiter__()
        await ait.__anext__()
        await orch.aclose()
        assert len(aexit_calls) == 1, f"Expected __aexit__ called once, got {len(aexit_calls)}"

    async def test_aclose_idempotent_after_exhaustion(self, monkeypatch) -> None:
        seed = "http://localhost:9999/"

        async def fake_process_page(page, url, scope):
            return ProcessResult(url, 200, [], None)

        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)

        config = CrawlConfig(seed_url=seed, depth=0)
        orch = CrawlOrchestrator(config)
        _ = [r async for r in orch]
        await orch.aclose()

    async def test_aclose_noop_before_iteration(self) -> None:
        config = CrawlConfig(seed_url="http://localhost:9999/", depth=0)
        orch = CrawlOrchestrator(config)
        await orch.aclose()

    async def test_aiter_reentrant_raises_runtime_error(self, monkeypatch) -> None:
        seed = "http://localhost:9999/"

        async def fake_process_page(page, url, scope):
            return ProcessResult(url, 200, [], None)

        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)

        config = CrawlConfig(seed_url=seed, depth=0)
        orch = CrawlOrchestrator(config)
        orch.__aiter__()
        with pytest.raises(RuntimeError, match="already iterating"):
            orch.__aiter__()

    async def test_aclose_suppresses_teardown_exception(self, monkeypatch) -> None:
        seed = "http://localhost:9999/"

        async def fake_process_page(page, url, scope):
            return ProcessResult(url, 200, ["http://localhost:9999/a"], None)

        monkeypatch.setattr("argus.crawler.BrowserManager", _stub_browser_manager())
        monkeypatch.setattr("argus.crawler.process_page", fake_process_page)

        config = CrawlConfig(seed_url=seed, depth=1)
        orch = CrawlOrchestrator(config)
        ait = orch.__aiter__()
        await ait.__anext__()

        real_gen = orch._gen

        class _ExplodingWrapper:

            def __aiter__(self):
                return self

            async def __anext__(self):
                return await real_gen.__anext__()

            async def aclose(self):
                raise RuntimeError("teardown boom")

        orch._gen = _ExplodingWrapper()

        await orch.aclose()
        assert orch._gen is None
