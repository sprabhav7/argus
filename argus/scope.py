"""Scope filter for the Argus crawler."""

from __future__ import annotations
from urllib.parse import urlsplit
from argus.models import CrawlConfig

__all__ = ["ScopeFilter"]


class ScopeFilter:
    __slots__ = ("_base",)

    def __init__(self, target_domain: str) -> None:
        assert target_domain, "target_domain must be a non-empty hostname"
        assert (
            "://" not in target_domain
        ), f"target_domain must be a bare hostname, not a URL — got {target_domain!r}"
        assert (
            "/" not in target_domain
        ), f"target_domain must be a bare hostname (no path) — got {target_domain!r}"
        self._base = target_domain.lower().removeprefix("www.")

    @classmethod
    def from_config(cls, config: CrawlConfig) -> ScopeFilter:
        host = urlsplit(config.seed_url).hostname
        assert host, f"seed_url has no hostname: {config.seed_url!r}"
        return cls(host)

    def accepts(self, url: str) -> bool:
        host = urlsplit(url).hostname
        if host is None:
            return False
        host = host.removeprefix("www.")
        return host == self._base or host.endswith("." + self._base)
