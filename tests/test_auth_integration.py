from __future__ import annotations
import json
import time
from pathlib import Path
from urllib.parse import urlsplit
import pytest
from argus.browser import BrowserManager
from argus.crawler import CrawlOrchestrator
from argus.models import CrawlConfig
from argus.reporter import Reporter


class TestAuthIntegration:
    @pytest.mark.smoke
    async def test_wall_detect_resume_authenticated_tag(
        self,
        local_http_server: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        wall_url = f"{local_http_server}/auth-required"
        host = urlsplit(local_http_server).hostname

        mgr_holder: dict = {}

        async def _grant_then_resume(timeout_s: float) -> None:
            mgr = mgr_holder["mgr"]
            assert (
                mgr._context is not None
            ), "BrowserContext must be initialized before resume injection"
            await mgr._context.add_cookies(
                [
                    {
                        "name": "argus_session",
                        "value": "ok",
                        "domain": host,
                        "path": "/",
                        "expires": -1,
                        "httpOnly": False,
                        "secure": False,
                        "sameSite": "Lax",
                    }
                ]
            )

        monkeypatch.setattr("argus.crawler.wait_for_user_resume", _grant_then_resume)

        config = CrawlConfig(
            seed_url=wall_url,
            depth=2,
            auth_timeout_s=5,
            auth_detect=True,
        )
        report_path = tmp_path / "report.json"

        async with BrowserManager(config) as mgr:
            mgr_holder["mgr"] = mgr
            reporter = Reporter(config, output_path=report_path)
            orch = CrawlOrchestrator(config, reporter=reporter)

            class _ShimBM:
                def __init__(self, _config):
                    pass

                async def __aenter__(self):
                    return mgr

                async def __aexit__(self, *_a):
                    return None

            monkeypatch.setattr("argus.crawler.BrowserManager", _ShimBM)

            async for result in orch:
                reporter.on_result(result)
            reporter.finalize()

        envelope = json.loads(report_path.read_text())
        assert envelope["auth"]["required"] is True
        assert envelope["auth"]["authenticated_from"] == wall_url
        event_types = [e["type"] for e in envelope["auth"]["events"]]
        assert "wall_detected" in event_types
        assert "human_resumed" in event_types
        assert all("ts" in e and "at" not in e for e in envelope["auth"]["events"])
        states = {r["auth_state"] for r in envelope["crawl"]["results"]}
        assert "authenticated" in states

    @pytest.mark.smoke
    async def test_wall_timeout_records_wall_and_expands_children(
        self,
        local_http_server: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        wall_url = f"{local_http_server}/auth-required"

        monkeypatch.setattr(
            "argus.auth_pause.sys.stdin.readline",
            lambda: (time.sleep(60), "\n")[1],
        )

        config = CrawlConfig(
            seed_url=wall_url,
            depth=2,
            auth_timeout_s=1,
            auth_detect=True,
        )
        report_path = tmp_path / "report.json"

        reporter = Reporter(config, output_path=report_path)
        orch = CrawlOrchestrator(config, reporter=reporter)
        async for result in orch:
            reporter.on_result(result)
        reporter.finalize()

        envelope = json.loads(report_path.read_text())
        wall_entries = envelope["auth"]["walls"]
        assert any(w["reason"] == "timeout" for w in wall_entries)
        event_types = [e["type"] for e in envelope["auth"]["events"]]
        assert "wall_detected" in event_types
        assert "wall_timeout" in event_types
        wall_results = [r for r in envelope["crawl"]["results"] if r["url"] == wall_url]
        assert wall_results
        assert wall_results[0]["auth_state"] == "auth_wall"
        assert wall_results[0]["links_found_count"] >= 0
        urls = [r["url"] for r in envelope["crawl"]["results"]]
        assert len(urls) > 1, f"D-AUTH-15: wall children must be enqueued; got {urls}"
        assert event_types.count("wall_timeout") <= 1

    @pytest.mark.smoke
    async def test_no_auth_detect_skips_block_entirely(
        self,
        local_http_server: str,
        tmp_path: Path,
    ) -> None:
        wall_url = f"{local_http_server}/auth-required"

        config = CrawlConfig(
            seed_url=wall_url,
            depth=2,
            auth_timeout_s=5,
            auth_detect=False,
        )
        report_path = tmp_path / "report.json"

        reporter = Reporter(config, output_path=report_path)
        orch = CrawlOrchestrator(config, reporter=reporter)
        async for result in orch:
            reporter.on_result(result)
        reporter.finalize()

        envelope = json.loads(report_path.read_text())
        assert envelope["auth"]["events"] == []
        assert envelope["auth"]["required"] is False
        states = {r["auth_state"] for r in envelope["crawl"]["results"]}
        assert states == {"anonymous"}


class TestCancellationCleanExit:
    @pytest.mark.smoke
    async def test_cancelled_at_prompt_continues_and_exits_cleanly(
        self,
        local_http_server: str,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        import asyncio as _asyncio

        wall_url = f"{local_http_server}/auth-required"

        async def _cancelled_prompt(timeout_s: float) -> None:
            await _asyncio.sleep(0.01)
            raise _asyncio.CancelledError()

        monkeypatch.setattr("argus.crawler.wait_for_user_resume", _cancelled_prompt)

        config = CrawlConfig(
            seed_url=wall_url,
            depth=2,
            auth_timeout_s=1,
            auth_detect=True,
        )
        report_path = tmp_path / "report.json"

        reporter = Reporter(config, output_path=report_path)
        orch = CrawlOrchestrator(config, reporter=reporter)

        start = time.monotonic()
        async for result in orch:
            reporter.on_result(result)
        reporter.finalize()
        elapsed = time.monotonic() - start

        assert elapsed < 5.0, (
            f"crawl took {elapsed:.2f}s after cancellation — expected < 5s. "
            f"Likely orphan readline thread held the loop. "
            f"Verify D-AUTH-14 daemon executor is in place."
        )

        envelope = json.loads(report_path.read_text())
        wall_entries = envelope["auth"]["walls"]
        assert any(
            w["reason"] == "user_skip" for w in wall_entries
        ), f"expected user_skip wall, got {wall_entries}"
        event_types = [e["type"] for e in envelope["auth"]["events"]]
        assert "wall_skipped" in event_types
        wall_results = [r for r in envelope["crawl"]["results"] if r["url"] == wall_url]
        assert wall_results
        assert wall_results[0]["auth_state"] == "auth_wall"
