from __future__ import annotations
import json
from pathlib import Path
import pytest
from argus.crawler import CrawlOrchestrator
from argus.models import CrawlConfig
from argus.reporter import Reporter


@pytest.mark.smoke
async def test_iframe_subframe_captured(local_http_server, tmp_path: Path) -> None:
    seed = f"{local_http_server}/assets-host"
    config = CrawlConfig(seed_url=seed, depth=0)
    reporter = Reporter(config, output_path=tmp_path / "r.json")
    orch = CrawlOrchestrator(config, reporter=reporter)
    async for r in orch:
        reporter.on_result(r)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    parsed = json.loads(path.read_text(encoding="utf-8"))
    urls = [item["url"] for item in parsed["assets"]["items"]]
    assert any(u.endswith("/static.js") for u in urls), f"missing /static.js in {urls!r}"
    assert any(u.endswith("/style.css") for u in urls), f"missing /style.css in {urls!r}"
    assert any(u.endswith("/img.png") for u in urls), f"missing /img.png in {urls!r}"
    assert any(u.endswith("/tracker.js") for u in urls), (
        f"D-16 violation: iframe /tracker.js missing — context-level "
        f"listener regression?  Got: {urls!r}"
    )
    assert parsed["assets"]["count"] == len(parsed["assets"]["items"])


@pytest.mark.smoke
async def test_envelope_contains_all_asset_types(local_http_server, tmp_path: Path) -> None:
    seed = f"{local_http_server}/assets-host"
    config = CrawlConfig(seed_url=seed, depth=0)
    reporter = Reporter(config, output_path=tmp_path / "r.json")
    orch = CrawlOrchestrator(config, reporter=reporter)
    async for r in orch:
        reporter.on_result(r)
    path = reporter.finalize(hit_max_pages=orch.hit_max_pages)
    parsed = json.loads(path.read_text(encoding="utf-8"))
    by_suffix: dict[str, str] = {}
    for item in parsed["assets"]["items"]:
        for suffix in ("/style.css", "/static.js", "/img.png", "/tracker.js"):
            if item["url"].endswith(suffix):
                by_suffix[suffix] = item["resource_type"]
    assert by_suffix.get("/style.css") == "stylesheet", f"got {by_suffix!r}"
    assert by_suffix.get("/static.js") == "script", f"got {by_suffix!r}"
    assert by_suffix.get("/img.png") == "image", f"got {by_suffix!r}"
    assert by_suffix.get("/tracker.js") == "script", f"got {by_suffix!r}"
