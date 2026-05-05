
from __future__ import annotations

import inspect

import pytest

from argus.models import CrawlConfig
from argus.scope import ScopeFilter


@pytest.mark.parametrize(
    "url",
    [
        "https://example.com/x",
        "https://example.com/",
        "https://example.com/a/b?q=1",
    ],
)
def test_accepts_exact_target_host(url: str) -> None:
    sf = ScopeFilter("example.com")
    assert sf.accepts(url) is True


@pytest.mark.parametrize(
    "target,url,expected",
    [
        ("example.com", "https://sub.example.com/x", True),
        ("example.com", "https://docs.example.com/x", True),
        ("example.com", "https://a.b.example.com/x", True),
        ("example.com", "https://api.v2.example.com/x", True),
    ],
)
def test_accepts_subdomain(target: str, url: str, expected: bool) -> None:
    assert ScopeFilter(target).accepts(url) is expected


@pytest.mark.parametrize(
    "target,url,expected",
    [
        ("example.com", "https://google.com/x", False),
        ("example.com", "https://other.com/x", False),
        ("example.com", "https://example.org/x", False),
    ],
)
def test_rejects_different_domain(target: str, url: str, expected: bool) -> None:
    assert ScopeFilter(target).accepts(url) is expected


@pytest.mark.parametrize(
    "target,url,expected",
    [
        ("example.com", "https://evil-example.com/x", False),
        ("example.com", "https://notexample.com/x", False),
        ("example.com", "https://myexample.com/x", False),
        ("example.com", "https://exampleXcom/x", False),
    ],
)
def test_rejects_lookalike_domain_no_dot_separator(target: str, url: str, expected: bool) -> None:
    assert ScopeFilter(target).accepts(url) is expected


@pytest.mark.parametrize(
    "target,url,expected",
    [
        ("www.example.com", "https://example.com/x", True),
        ("example.com", "https://www.example.com/x", True),
        ("www.example.com", "https://www.example.com/x", True),
        ("example.com", "https://example.com/x", True),
        ("www.example.com", "https://docs.example.com/x", True),
    ],
)
def test_www_symmetric_stripping(target: str, url: str, expected: bool) -> None:
    assert ScopeFilter(target).accepts(url) is expected


def test_www_stripping_does_not_mutate_url() -> None:
    sf = ScopeFilter("example.com")
    url = "https://www.example.com/x"
    assert sf.accepts(url) is True
    assert url == "https://www.example.com/x"


@pytest.mark.parametrize(
    "target,url,expected",
    [
        ("192.168.1.1", "http://192.168.1.1/admin", True),
        ("192.168.1.1", "http://192.168.1.1:8080/x", True),
        ("192.168.1.1", "http://192.168.1.2/admin", False),
        ("192.168.1.1", "https://example.com/x", False),
        ("10.0.0.5", "http://10.0.0.5/", True),
    ],
)
def test_ip_seed_accepts_same_ip_only(target: str, url: str, expected: bool) -> None:
    assert ScopeFilter(target).accepts(url) is expected


@pytest.mark.parametrize(
    "seed_url,url,expected",
    [
        ("https://example.com/", "https://docs.example.com/x", True),
        ("https://example.com/admin", "https://example.com/x", True),
        ("https://example.com/?q=1", "https://example.com/about", True),
        ("https://example.com:8080/", "https://example.com/x", True),
        ("https://www.example.com/", "https://example.com/about", True),
        ("https://example.com/", "https://google.com/x", False),
    ],
)
def test_from_config_derives_target_from_seed_url(seed_url: str, url: str, expected: bool) -> None:
    config = CrawlConfig(seed_url, None)
    assert ScopeFilter.from_config(config).accepts(url) is expected


def test_post_redirect_recheck_off_site_rejected() -> None:
    sf = ScopeFilter("example.com")
    pre_redirect_candidate = "https://example.com/login"
    post_redirect_landing = "https://attacker.com/phish"
    assert sf.accepts(pre_redirect_candidate) is True
    assert sf.accepts(post_redirect_landing) is False
    assert sf.accepts("https://docs.example.com/final") is True


def test_accepts_returns_bool_not_truthy_string() -> None:
    sf = ScopeFilter("example.com")
    result_true = sf.accepts("https://example.com/x")
    assert result_true is True
    result_false = sf.accepts("https://google.com/x")
    assert result_false is False


def test_constructor_rejects_url_or_path_input() -> None:
    with pytest.raises(AssertionError):
        ScopeFilter("https://example.com")
    with pytest.raises(AssertionError):
        ScopeFilter("example.com/path")
    with pytest.raises(AssertionError):
        ScopeFilter("")


def test_accepts_returns_false_for_url_with_no_hostname() -> None:
    sf = ScopeFilter("example.com")
    assert sf.accepts("/just/a/path") is False


def test_no_browser_or_playwright_import() -> None:
    import argus.scope

    source = inspect.getsource(argus.scope)
    assert "import playwright" not in source.lower()
    assert "from playwright" not in source.lower()
    assert "import requests" not in source
    assert "import httpx" not in source
    assert "from requests" not in source
    assert "from httpx" not in source
