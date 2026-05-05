
from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import quote

import pytest

from argus.crawler import CrawlOrchestrator
from argus.models import CrawlConfig
from argus.reporter import Reporter


@pytest.mark.smoke
async def test_external_recorded(
    local_http_server: str, external_http_server: str, tmp_path: Path
) -> None:
    target = f"{external_http_server}/ext-page"
    seed = f"{local_http_server}/has-external-link?to={quote(target, safe='')}"
    config = CrawlConfig(seed_url=seed, depth=None)
    reporter = Reporter(config, output_path=tmp_path / "r.json")
    orch = CrawlOrchestrator(config, reporter=reporter)
    async for r in orch:
        reporter.on_result(r)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    parsed = json.loads(path.read_text(encoding="utf-8"))

    assert parsed["external"]["count"] == 1
    item = parsed["external"]["items"][0]
    assert item["status_code"] == 200
    assert item["page_title"] is not None
    assert any("third-host" in link for link in item["links_found"])


@pytest.mark.smoke
async def test_listener_suspended_during_drain(
    local_http_server: str, external_http_server: str, tmp_path: Path
) -> None:
    target = f"{external_http_server}/ext-page"
    seed = f"{local_http_server}/has-external-link?to={quote(target, safe='')}"
    config = CrawlConfig(seed_url=seed, depth=None)
    reporter = Reporter(config, output_path=tmp_path / "r.json")
    orch = CrawlOrchestrator(config, reporter=reporter)
    async for r in orch:
        reporter.on_result(r)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    parsed = json.loads(path.read_text(encoding="utf-8"))

    ext_host = external_http_server.split("//", 1)[1]
    polluted = [a for a in parsed["assets"]["items"] if ext_host in a["url"]]
    assert polluted == [], (
        f"D-19 violation: external assets leaked into assets section: {polluted!r}"
    )


@pytest.mark.smoke
async def test_second_order_external_not_recursed(
    local_http_server: str, external_http_server: str, tmp_path: Path
) -> None:
    target = f"{external_http_server}/ext-page"
    seed = f"{local_http_server}/has-external-link?to={quote(target, safe='')}"
    config = CrawlConfig(seed_url=seed, depth=None)
    reporter = Reporter(config, output_path=tmp_path / "r.json")
    orch = CrawlOrchestrator(config, reporter=reporter)
    async for r in orch:
        reporter.on_result(r)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    parsed = json.loads(path.read_text(encoding="utf-8"))

    items = parsed["external"]["items"]
    assert parsed["external"]["count"] == 1
    assert any("third-host.example.invalid" in link for link in items[0]["links_found"])
    third_host_items = [it for it in items if "third-host" in it["url"]]
    assert third_host_items == []
