"""Argus data models — frozen stdlib dataclasses for crawl config and per-page results."""

from __future__ import annotations
from dataclasses import dataclass
from argus.extractor import normalize_url

__all__ = ["CrawlConfig", "CrawlResult", "PauseTimeout", "SeedRedirectError", "normalize_url"]


class SeedRedirectError(Exception):
    """Raised when the seed URL redirects to a non-http(s) scheme."""


class PauseTimeout(Exception):
    """Raised when the user does not press Enter within the auth-wall timeout."""


@dataclass(frozen=True)
class CrawlConfig:
    seed_url: str
    depth: int | None
    auth_timeout_s: int = 120
    auth_detect: bool = True

    def __post_init__(self) -> None:
        assert (
            self.depth is None or self.depth >= 0
        ), f"depth must be None or >= 0, got {self.depth!r}"
        assert self.seed_url.startswith(
            ("http://", "https://")
        ), f"seed_url must start with http:// or https://, got {self.seed_url!r}"
        assert self.auth_timeout_s >= 1, (
            f"auth_timeout_s must be >= 1, got {self.auth_timeout_s!r}"
        )


@dataclass(frozen=True)
class CrawlResult:
    url: str
    status_code: int | None
    found_at: str | None
    depth: int
    timestamp: str
    links_found_count: int
    page_title: str | None
    error: str | None 
    auth_state: str = "anonymous"
