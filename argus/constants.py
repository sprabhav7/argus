"""Module-neutral constants shared across argus subsystems."""

from __future__ import annotations

__all__ = [
    "MAX_PAGES_DEFAULT",
    "MAX_EXTERNAL_HOSTS_DEFAULT",
    "MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT",
]

MAX_PAGES_DEFAULT: int = 1000
MAX_EXTERNAL_HOSTS_DEFAULT: int = 50
MAX_EXTERNAL_PAGES_PER_HOST_DEFAULT: int = 1
