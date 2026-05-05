"""URL canonicalization for the Argus crawler."""

from __future__ import annotations

from urllib.parse import (
    parse_qsl,
    urlencode,
    urljoin,
    urlsplit,
    urlunsplit,
)

_ALLOWED_SCHEMES = frozenset({"http", "https"})
_DEFAULT_PORTS: dict[str, int] = {"http": 80, "https": 443}


def normalize_url(raw: str, base: str | None) -> str | None:

    if not raw or not raw.strip():
        return None

    joined = urljoin(base, raw) if base is not None else raw

    try:
        parts = urlsplit(joined)
    except ValueError:
        return None

    scheme = parts.scheme.lower()
    if scheme not in _ALLOWED_SCHEMES:
        return None

    hostname = (parts.hostname or "").lower()
    if not hostname:
        # No host means no usable URL (e.g. `http:///path` — pathological).
        return None

    netloc_host = f"[{hostname}]" if ":" in hostname else hostname
    port = parts.port
    if port is not None and port != _DEFAULT_PORTS.get(scheme):
        netloc = f"{netloc_host}:{port}"
    else:
        netloc = netloc_host

    path = parts.path
    if path == "":
        path = "/"
    elif path != "/" and path.endswith("/"):
        path = path.rstrip("/") or "/"

    query = ""
    if parts.query:
        pairs = parse_qsl(parts.query, keep_blank_values=True)
        if pairs:
            pairs.sort(key=lambda kv: kv[0])
            query = urlencode(pairs)
    # Empty query string drops the `?` automatically because urlunsplit only
    # emits `?` when query is truthy.

    return urlunsplit((scheme, netloc, path, query, ""))
