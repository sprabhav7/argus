from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from typer.testing import CliRunner

from argus.cli import app

runner = CliRunner()


def test_help_shows_both_flags() -> None:
    result = runner.invoke(app, ["--help"])
    assert result.exit_code == 0
    assert "--url" in result.stdout
    assert "--depth" in result.stdout


def test_missing_url_errors() -> None:
    result = runner.invoke(app, ["--depth", "1"])
    assert result.exit_code != 0


def test_negative_depth_rejected() -> None:
    result = runner.invoke(app, ["--url", "https://example.com", "--depth", "-1"])
    assert result.exit_code != 0


def test_invalid_url_scheme_rejected() -> None:
    result = runner.invoke(app, ["--url", "ftp://example.com"])
    assert result.exit_code != 0
    combined = result.stdout + (result.stderr or "")
    assert "AssertionError" not in combined
    assert "http://" in combined or "https://" in combined


def test_keyboardinterrupt_exits_130(monkeypatch: pytest.MonkeyPatch) -> None:
    async def _raises_ki(
        url: str,
        depth: int | None,
        report: Path | None,
        auth_timeout: int,
        auth_detect: bool,
    ) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr("argus.cli._crawl_async", _raises_ki)
    result = runner.invoke(app, ["--url", "https://example.com"])
    assert result.exit_code == 130


def test_seed_redirect_error_converts_to_badparameter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from argus.crawler import SeedRedirectError

    async def _raises_sre(
        url: str,
        depth: int | None,
        report: Path | None,
        auth_timeout: int,
        auth_detect: bool,
    ) -> None:
        raise SeedRedirectError("seed URL redirected to unsupported scheme: mailto:foo@bar")

    monkeypatch.setattr("argus.cli._crawl_async", _raises_sre)
    result = runner.invoke(app, ["--url", "https://example.com"])
    assert result.exit_code != 0
    combined = result.stdout + (result.stderr or "")
    assert "AssertionError" not in combined
    assert "Traceback" not in combined
    assert "unsupported scheme" in combined
    assert "mailto:" in combined


def test_hit_max_pages_threaded_into_json(
    local_http_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("argus.crawler.MAX_PAGES_DEFAULT", 1)
    result = runner.invoke(app, ["--url", f"{local_http_server}/site-a/index"])
    assert result.exit_code == 0, result.output
    parsed = json.loads((tmp_path / "argus-report.json").read_text(encoding="utf-8"))
    assert parsed["crawl"]["hit_max_pages"] is True


class TestAuthFlags:

    def test_help_shows_auth_flags(self) -> None:
        result = runner.invoke(app, ["--help"])
        assert result.exit_code == 0
        assert "--auth-timeout" in result.stdout
        assert "--no-auth-detect" in result.stdout

    def test_auth_timeout_threads_to_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict = {}

        async def _capture(url, depth, report, auth_timeout, auth_detect):
            captured.update(
                url=url,
                depth=depth,
                report=report,
                auth_timeout=auth_timeout,
                auth_detect=auth_detect,
            )

        monkeypatch.setattr("argus.cli._crawl_async", _capture)
        result = runner.invoke(
            app,
            ["--url", "https://example.com", "--auth-timeout", "60"],
        )
        assert result.exit_code == 0, result.stdout
        assert captured["auth_timeout"] == 60

    def test_no_auth_detect_disables(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict = {}

        async def _capture(url, depth, report, auth_timeout, auth_detect):
            captured.update(auth_timeout=auth_timeout, auth_detect=auth_detect)

        monkeypatch.setattr("argus.cli._crawl_async", _capture)
        result = runner.invoke(
            app,
            ["--url", "https://example.com", "--no-auth-detect"],
        )
        assert result.exit_code == 0, result.stdout
        assert captured["auth_detect"] is False

    def test_default_auth_flags_when_omitted(self, monkeypatch: pytest.MonkeyPatch) -> None:
        captured: dict = {}

        async def _capture(url, depth, report, auth_timeout, auth_detect):
            captured.update(auth_timeout=auth_timeout, auth_detect=auth_detect)

        monkeypatch.setattr("argus.cli._crawl_async", _capture)
        result = runner.invoke(app, ["--url", "https://example.com"])
        assert result.exit_code == 0, result.stdout
        assert captured["auth_timeout"] == 120
        assert captured["auth_detect"] is True

    def test_auth_timeout_min_one_rejected(self) -> None:
        result = runner.invoke(
            app,
            ["--url", "https://example.com", "--auth-timeout", "0"],
        )
        assert result.exit_code != 0


@pytest.mark.smoke
def test_cli_end_to_end_smoke(
    local_http_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = subprocess.run(
        [sys.executable, "-m", "argus", "--url", f"{local_http_server}/site-a/index"],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    report = tmp_path / "argus-report.json"
    assert report.exists()
    parsed = json.loads(report.read_text(encoding="utf-8"))
    assert parsed["metadata"]["seed_url"].endswith("/site-a/index")
    assert parsed["crawl"]["total_count"] == 4
    assert parsed["crawl"]["hit_max_pages"] is False


@pytest.mark.smoke
def test_cli_depth_cap_smoke(
    local_http_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            "-m",
            "argus",
            "--url",
            f"{local_http_server}/site-a/index",
            "--depth",
            "1",
        ],
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert result.returncode == 0, result.stderr
    parsed = json.loads((tmp_path / "argus-report.json").read_text(encoding="utf-8"))
    urls = [r["url"] for r in parsed["crawl"]["results"]]
    assert not any(u.endswith("/site-a/deep") for u in urls)
