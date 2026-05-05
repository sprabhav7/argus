
from __future__ import annotations

import dataclasses

import pytest

from argus.models import CrawlConfig, CrawlResult, normalize_url


class TestCrawlConfigConstruction:

    def test_constructs_with_https_url_and_int_depth(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=3)
        assert config.seed_url == "https://example.com"
        assert config.depth == 3

    def test_constructs_with_none_depth(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=None)
        assert config.depth is None

    def test_constructs_with_depth_zero(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=0)
        assert config.depth == 0

    def test_constructs_with_http_url(self) -> None:
        config = CrawlConfig(seed_url="http://example.com", depth=1)
        assert config.seed_url == "http://example.com"


class TestCrawlConfigFrozen:

    def test_assigning_to_seed_url_raises(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=1)
        with pytest.raises(dataclasses.FrozenInstanceError):
            config.seed_url = "https://other.com"

    def test_assigning_to_depth_raises(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=1)
        with pytest.raises(dataclasses.FrozenInstanceError):
            config.depth = 5

    def test_is_hashable(self) -> None:
        config = CrawlConfig(seed_url="https://example.com", depth=1)
        assert hash(config) is not None


class TestCrawlConfigValidation:

    def test_negative_depth_raises(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="https://example.com", depth=-1)

    def test_non_http_scheme_raises(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="ftp://example.com", depth=None)

    def test_javascript_scheme_raises(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="javascript:void(0)", depth=None)

    def test_empty_url_raises(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="", depth=None)


class TestCrawlResultConstruction:

    def test_success_path_all_fields_populated(self) -> None:
        result = CrawlResult(
            url="https://example.com/about",
            status_code=200,
            found_at="https://example.com/",
            depth=1,
            timestamp="2026-04-26T15:42:01Z",
            links_found_count=12,
            page_title="About Us",
            error=None,
        )
        assert result.url == "https://example.com/about"
        assert result.status_code == 200
        assert result.found_at == "https://example.com/"
        assert result.depth == 1
        assert result.timestamp == "2026-04-26T15:42:01Z"
        assert result.links_found_count == 12
        assert result.page_title == "About Us"
        assert result.error is None

    def test_failure_path_status_none_with_error(self) -> None:
        result = CrawlResult(
            url="https://example.com/slow",
            status_code=None,
            found_at="https://example.com/",
            depth=1,
            timestamp="2026-04-26T15:42:30Z",
            links_found_count=0,
            page_title=None,
            error="timeout",
        )
        assert result.status_code is None
        assert result.error == "timeout"
        assert result.page_title is None

    def test_seed_url_has_found_at_none(self) -> None:
        result = CrawlResult(
            url="https://example.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-04-26T15:42:00Z",
            links_found_count=5,
            page_title="Home",
            error=None,
        )
        assert result.found_at is None
        assert result.depth == 0


class TestCrawlResultFrozen:

    def test_assigning_to_url_raises(self) -> None:
        result = CrawlResult(
            url="https://example.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-04-26T15:42:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
        )
        with pytest.raises(dataclasses.FrozenInstanceError):
            result.url = "https://other.com/"


class TestPublicApiReExport:

    def test_normalize_url_is_importable_from_models(self) -> None:
        assert callable(normalize_url)
        from argus.extractor import normalize_url as extractor_fn

        assert normalize_url is extractor_fn

    def test_normalize_url_re_export_works_end_to_end(self) -> None:
        assert normalize_url("https://Example.COM/page#x", None) == "https://example.com/page"


class TestCrawlConfigAuthFields:

    def test_default_auth_timeout_s_is_120(self) -> None:
        config = CrawlConfig(seed_url="https://x.com", depth=None)
        assert config.auth_timeout_s == 120

    def test_default_auth_detect_is_true(self) -> None:
        config = CrawlConfig(seed_url="https://x.com", depth=None)
        assert config.auth_detect is True

    def test_explicit_auth_timeout_s_accepted(self) -> None:
        config = CrawlConfig(seed_url="https://x.com", depth=None, auth_timeout_s=5)
        assert config.auth_timeout_s == 5

    def test_auth_detect_false_accepted(self) -> None:
        config = CrawlConfig(seed_url="https://x.com", depth=None, auth_detect=False)
        assert config.auth_detect is False

    def test_zero_auth_timeout_rejected(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="https://x.com", depth=None, auth_timeout_s=0)

    def test_negative_auth_timeout_rejected(self) -> None:
        with pytest.raises(AssertionError):
            CrawlConfig(seed_url="https://x.com", depth=None, auth_timeout_s=-1)


class TestCrawlResultAuthState:

    def test_default_is_anonymous(self) -> None:
        result = CrawlResult(
            url="https://x.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-05-03T00:00:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
        )
        assert result.auth_state == "anonymous"

    def test_explicit_auth_state_authenticated(self) -> None:
        result = CrawlResult(
            url="https://x.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-05-03T00:00:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
            auth_state="authenticated",
        )
        assert result.auth_state == "authenticated"

    def test_explicit_auth_state_auth_wall(self) -> None:
        result = CrawlResult(
            url="https://x.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-05-03T00:00:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
            auth_state="auth_wall",
        )
        assert result.auth_state == "auth_wall"

    def test_crawl_result_auth_state_roundtrip_via_asdict(self) -> None:
        r = CrawlResult(
            url="https://x.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-05-03T00:00:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
            auth_state="authenticated",
        )
        assert dataclasses.asdict(r)["auth_state"] == "authenticated"

    def test_existing_construction_still_works_without_auth_state(self) -> None:
        r = CrawlResult(
            url="https://x.com/",
            status_code=200,
            found_at=None,
            depth=0,
            timestamp="2026-05-03T00:00:00Z",
            links_found_count=0,
            page_title=None,
            error=None,
        )
        assert r.auth_state == "anonymous"
