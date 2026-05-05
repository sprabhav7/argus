from __future__ import annotations
import pytest
from argus.auth import (
    LOGIN_PATH_REGEX,
    AuthSignal,
    classify,
    matches_login_path,
    path_hints_login,
)

class TestClassifyTruthTable:
    @pytest.mark.parametrize(
        "status_code,page_url,has_password_input,expected",
        [
            pytest.param(
                401,
                "https://app.example.com/dashboard",
                False,
                AuthSignal.WALL,
                id="401-overrides-everything",
            ),
            pytest.param(
                401,
                "https://app.example.com/login",
                True,
                AuthSignal.WALL,
                id="401-wins-even-with-password-and-login-path",
            ),
            pytest.param(
                200,
                "https://app.example.com/login",
                True,
                AuthSignal.WALL,
                id="password-plus-login-path-is-wall",
            ),
            pytest.param(
                200,
                "https://app.example.com/login",
                False,
                AuthSignal.WALL,
                id="login-path-alone-is-wall",
            ),
            pytest.param(
                200,
                "https://app.example.com/dashboard",
                True,
                AuthSignal.LIKELY,
                id="password-alone-is-likely",
            ),
            pytest.param(
                403,
                "https://app.example.com/admin",
                False,
                AuthSignal.LIKELY,
                id="403-alone-is-likely",
            ),
            pytest.param(
                200,
                "https://app.example.com/",
                False,
                AuthSignal.NONE,
                id="root-anonymous-is-none",
            ),
            pytest.param(
                200,
                "https://app.example.com/blog/login-flow-explained",
                False,
                AuthSignal.NONE,
                id="blog-with-login-substring-is-none-segment-anchored",
            ),
            pytest.param(
                404,
                "https://app.example.com/login",
                False,
                AuthSignal.WALL,
                id="login-path-wins-even-with-404",
            ),
            pytest.param(
                None,
                "https://app.example.com/",
                False,
                AuthSignal.NONE,
                id="no-status-root-is-none",
            ),
            pytest.param(
                None,
                "https://app.example.com/login",
                False,
                AuthSignal.WALL,
                id="login-path-wall-even-when-status-is-none",
            ),
        ],
    )
    def test_classify_truth_table(
        self,
        status_code: int | None,
        page_url: str,
        has_password_input: bool,
        expected: AuthSignal,
    ) -> None:
        assert classify(status_code, page_url, has_password_input) is expected


class TestLoginPathRegex:

    def test_login_matches(self) -> None:
        assert matches_login_path("https://x/login") is True

    def test_signin_matches(self) -> None:
        assert matches_login_path("https://x/signin") is True

    def test_sign_in_matches(self) -> None:
        assert matches_login_path("https://x/sign-in") is True

    def test_signup_matches(self) -> None:
        assert matches_login_path("https://x/signup") is True

    def test_sign_up_matches(self) -> None:
        assert matches_login_path("https://x/sign-up") is True

    def test_sso_matches(self) -> None:
        assert matches_login_path("https://x/sso") is True

    def test_saml_matches(self) -> None:
        assert matches_login_path("https://x/saml") is True

    def test_oauth_authorize_matches(self) -> None:
        assert matches_login_path("https://x/oauth/authorize") is True

    def test_authenticate_matches(self) -> None:
        assert matches_login_path("https://x/authenticate") is True

    def test_account_login_matches(self) -> None:
        assert matches_login_path("https://x/account/login") is True

    def test_users_sign_in_matches(self) -> None:
        assert matches_login_path("https://x/users/sign_in") is True

    def test_auth_matches(self) -> None:
        assert matches_login_path("https://x/auth") is True

    def test_case_insensitive_signin(self) -> None:
        assert matches_login_path("https://x/SignIn") is True

    def test_case_insensitive_login_uppercase(self) -> None:
        assert matches_login_path("https://x/LOGIN") is True

    def test_trailing_slash_matches(self) -> None:
        assert matches_login_path("https://x/login/") is True

    def test_query_string_does_not_break_match(self) -> None:
        assert matches_login_path("https://x/login?next=/x") is True

    def test_segment_anchored_blog_login_rejected(self) -> None:
        assert matches_login_path("https://x/blog/login-flow-explained") is False

    def test_segment_anchored_auth_helpers_rejected(self) -> None:
        assert matches_login_path("https://x/auth-helpers/foo") is False

    def test_root_path_does_not_match(self) -> None:
        assert matches_login_path("https://x/") is False

    def test_empty_path_treated_as_root(self) -> None:
        assert matches_login_path("https://x") is False


def test_login_path_regex_is_compiled() -> None:
    import re

    assert isinstance(LOGIN_PATH_REGEX, re.Pattern)
    assert LOGIN_PATH_REGEX.flags & re.IGNORECASE


def test_auth_signal_enum_values() -> None:
    assert {s.name for s in AuthSignal} == {"NONE", "LIKELY", "WALL"}
    assert AuthSignal.NONE.value == "none"
    assert AuthSignal.LIKELY.value == "likely"
    assert AuthSignal.WALL.value == "wall"


class TestCompositeSignals:
    def test_linkedin_authwall_two_weak_signals_is_wall(self) -> None:
        assert (
            classify(
                200,
                "https://www.linkedin.com/authwall?session_redirect=https%3A%2F%2Fwww.linkedin.com%2Fin%2Ffoo",
                has_password_input=False,
                has_login_button=True,
                path_hint=True,
            )
            is AuthSignal.WALL
        )

    def test_two_weak_signals_password_plus_button_is_wall(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/foo",
                has_password_input=True,
                has_login_button=True,
                path_hint=False,
            )
            is AuthSignal.WALL
        )

    def test_two_weak_signals_path_hint_plus_password_is_wall(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/users/auth-callback",
                has_password_input=True,
                has_login_button=False,
                path_hint=True,
            )
            is AuthSignal.WALL
        )

    def test_path_hint_alone_is_likely(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/foo",
                has_password_input=False,
                has_login_button=False,
                path_hint=True,
            )
            is AuthSignal.LIKELY
        )

    def test_login_button_alone_is_likely(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/foo",
                has_password_input=False,
                has_login_button=True,
                path_hint=False,
            )
            is AuthSignal.LIKELY
        )

    def test_password_alone_is_likely_preserved(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/dashboard",
                has_password_input=True,
                has_login_button=False,
                path_hint=False,
            )
            is AuthSignal.LIKELY
        )

    def test_zero_weak_signals_status_200_is_none(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/",
                has_password_input=False,
                has_login_button=False,
                path_hint=False,
            )
            is AuthSignal.NONE
        )

    def test_path_strong_overrides_composite_rule(self) -> None:
        assert (
            classify(
                200,
                "https://example.com/login",
                has_password_input=False,
                has_login_button=False,
                path_hint=False,
            )
            is AuthSignal.WALL
        )

    def test_401_overrides_composite_rule(self) -> None:
        assert (
            classify(
                401,
                "https://example.com/",
                has_password_input=False,
                has_login_button=True,
                path_hint=True,
            )
            is AuthSignal.WALL
        )

    def test_403_alone_still_likely_preserved(self) -> None:
        assert (
            classify(
                403,
                "https://example.com/admin",
                has_password_input=False,
                has_login_button=False,
                path_hint=False,
            )
            is AuthSignal.LIKELY
        )

    def test_default_kwargs_backwards_compatible(self) -> None:

        assert classify(200, "https://example.com/login", False) is AuthSignal.WALL
        assert classify(200, "https://example.com/", False) is AuthSignal.NONE
        assert classify(401, "https://example.com/", False) is AuthSignal.WALL


class TestPathHintsLogin:
    def test_linkedin_authwall_is_path_hint(self) -> None:
        assert (
            path_hints_login(
                "https://www.linkedin.com/authwall?session_redirect=https%3A%2F%2Fexample.com"
            )
            is True
        )

    def test_strict_login_path_returns_false(self) -> None:
        assert path_hints_login("https://example.com/login") is False

    def test_unrelated_path_returns_false(self) -> None:
        assert path_hints_login("https://example.com/dashboard") is False

    def test_segment_substring_auth_is_hint(self) -> None:
        assert path_hints_login("https://example.com/users/auth-callback") is True

    def test_segment_substring_login_is_hint(self) -> None:
        assert path_hints_login("https://example.com/blog/login-flow-explained") is True

    def test_strict_signin_returns_false(self) -> None:
        assert path_hints_login("https://example.com/signin") is False

    def test_strict_oauth_authorize_returns_false(self) -> None:
        assert path_hints_login("https://example.com/oauth/authorize") is False

    def test_root_path_returns_false(self) -> None:
        assert path_hints_login("https://example.com/") is False

    def test_case_insensitive_auth_segment(self) -> None:
        assert path_hints_login("https://example.com/AuthFlow") is True

    def test_case_insensitive_login_segment(self) -> None:
        assert path_hints_login("https://example.com/MyLoginRedirect") is True
