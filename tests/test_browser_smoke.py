from __future__ import annotations
import pytest
from argus.browser import BrowserManager
from argus.models import CrawlConfig


@pytest.mark.smoke
async def test_real_headed_launch() -> None:
    config = CrawlConfig(seed_url="https://example.com", depth=None)
    async with BrowserManager(config) as mgr:
        page = await mgr.new_page()
        ok = await mgr.goto(page, "https://example.com")
        assert (
            ok is True
        ), "BROWSER-01 + SC#3: real navigation should succeed within default 15s timeout"
