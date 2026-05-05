
from __future__ import annotations

import pytest

from argus.extractor import normalize_url


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://example.com/page#section", "https://example.com/page"),
        ("https://example.com/page#", "https://example.com/page"),
    ],
)
def test_strips_fragment(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://Example.COM/x", "https://example.com/x"),
        ("HTTPS://example.com/x", "https://example.com/x"),
        ("HtTpS://Example.Com/x", "https://example.com/x"),
    ],
)
def test_lowercases_host_and_scheme(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://example.com:80/x", "http://example.com/x"),
        ("https://example.com:443/x", "https://example.com/x"),
    ],
)
def test_strips_default_ports(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://example.com:8080/x", "http://example.com:8080/x"),
        ("http://example.com:443/x", "http://example.com:443/x"),
        ("https://example.com:80/x", "https://example.com:80/x"),
    ],
)
def test_preserves_non_default_ports(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://example.com/foo/", "https://example.com/foo"),
        ("https://example.com/a/b/", "https://example.com/a/b"),
    ],
)
def test_strips_trailing_slash_on_non_root(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


def test_preserves_root_slash() -> None:
    assert normalize_url("https://example.com/", None) == "https://example.com/"


def test_sorts_query_params() -> None:
    assert normalize_url("https://example.com/?b=2&a=1", None) == "https://example.com/?a=1&b=2"


def test_preserves_multi_value_param_order() -> None:
    assert normalize_url("https://example.com/?a=2&a=1", None) == "https://example.com/?a=2&a=1"


def test_empty_query_drops_question_mark() -> None:
    assert normalize_url("https://example.com/?", None) == "https://example.com/"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://example.com/index.html", "https://example.com/index.html"),
        ("https://example.com/index.php", "https://example.com/index.php"),
        ("https://example.com/default.htm", "https://example.com/default.htm"),
    ],
)
def test_does_not_collapse_index_files(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


@pytest.mark.parametrize(
    "raw,base,expected",
    [
        ("/about", "https://example.com/page", "https://example.com/about"),
        ("../docs", "https://example.com/a/b/", "https://example.com/a/docs"),
    ],
)
def test_resolves_relative_urls(raw: str, base: str, expected: str) -> None:
    assert normalize_url(raw, base) == expected


def test_resolves_protocol_relative_urls() -> None:
    assert (
        normalize_url("//cdn.example.com/x", "https://example.com/p") == "https://cdn.example.com/x"
    )


def test_absolute_raw_ignores_base() -> None:
    assert normalize_url("https://other.com/x", "https://example.com/p") == "https://other.com/x"


@pytest.mark.parametrize(
    "raw",
    [
        "javascript:void(0)",
        "mailto:user@example.com",
        "tel:+1234567890",
        "data:text/plain,hello",
        "ftp://example.com/x",
        "file:///etc/passwd",
        "blob:https://example.com/uuid",
    ],
)
def test_rejects_non_http_schemes(raw: str) -> None:
    assert normalize_url(raw, None) is None


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "\t\n  ",
        "ht!tp://broken",
    ],
)
def test_rejects_empty_or_malformed_input(raw: str) -> None:
    assert normalize_url(raw, None) is None


def test_relative_raw_with_no_base_returns_none() -> None:
    assert normalize_url("/about", None) is None


def test_absolute_raw_with_no_base_works() -> None:
    assert normalize_url("https://example.com/x", None) == "https://example.com/x"


def test_combined_normalization_relative_caps_fragment(
    argus_base_url: str,
) -> None:
    assert normalize_url("/About#top", "https://Example.COM/") == "https://example.com/About"


def test_combined_normalization_trailing_slash_sort_query_fragment() -> None:
    assert (
        normalize_url("https://example.com/foo/?b=2&a=1#x", None)
        == "https://example.com/foo?a=1&b=2"
    )


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("http://[::1]:8080/x", "http://[::1]:8080/x"),
        ("http://[::1]:80/x", "http://[::1]/x"),
    ],
)
def test_ipv6_host_preserves_brackets(raw: str, expected: str) -> None:
    assert normalize_url(raw, None) == expected


def test_empty_path_becomes_root_slash() -> None:
    once = normalize_url("https://example.com", None)
    twice = normalize_url("https://example.com", None)
    assert once == "https://example.com/"
    assert twice == once


def test_idn_punycode_pins_urllib_behavior() -> None:
    assert normalize_url("https://münchen.de/x", None) == "https://münchen.de/x"


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("https://user:pass@example.com/x", "https://example.com/x"),
        ("https://user@example.com/x", "https://example.com/x"),
    ],
)
def test_strips_userinfo(raw: str, expected: str) -> None:
    assert normalize_url(raw, expected) is not None
    assert normalize_url(raw, None) == expected
