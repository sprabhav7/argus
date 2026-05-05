from __future__ import annotations

import re
from enum import Enum
from urllib.parse import urlsplit

__all__ = [
    "AuthSignal",
    "LOGIN_PATH_REGEX",
    "matches_login_path",
    "path_hints_login",
    "classify",
]


class AuthSignal(Enum):

    NONE = "none"
    LIKELY = "likely"
    WALL = "wall"

LOGIN_PATH_REGEX = re.compile(
    r"^/(login|signin|sign-in|signup|sign-up|sso|saml|oauth/authorize|"
    r"authenticate|account/login|users/sign_in|auth)(/|$)",
    re.IGNORECASE,
)


def matches_login_path(page_url: str) -> bool:
    path = urlsplit(page_url).path or "/"
    return bool(LOGIN_PATH_REGEX.match(path))


def path_hints_login(page_url: str) -> bool:
    path = urlsplit(page_url).path or "/"
    if LOGIN_PATH_REGEX.match(path):
        return False
    for segment in path.split("/"):
        if not segment:
            continue
        seg_lower = segment.lower()
        if "auth" in seg_lower or "login" in seg_lower:
            return True
    return False


def classify(
    status_code: int | None,
    page_url: str,
    has_password_input: bool,
    has_login_button: bool = False,
    path_hint: bool = False,
) -> AuthSignal:
    if status_code == 401:
        return AuthSignal.WALL
    if matches_login_path(page_url):
        return AuthSignal.WALL
    weak_count = int(path_hint) + int(has_password_input) + int(has_login_button)
    if weak_count >= 2:
        return AuthSignal.WALL
    if status_code == 403 or weak_count == 1:
        return AuthSignal.LIKELY
    return AuthSignal.NONE
