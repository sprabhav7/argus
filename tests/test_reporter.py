
from __future__ import annotations

import io
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

from argus import __version__
from argus.models import CrawlConfig, CrawlResult
from argus.reporter import SCHEMA_VERSION, AssetRef, ExternalRef, Reporter

ISO_Z_RE = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z$")


def _make_result(
    url: str = "https://example.com/",
    *,
    status_code: int | None = 200,
    found_at: str | None = None,
    depth: int = 0,
    timestamp: str = "2026-05-02T16:54:01Z",
    links_found_count: int = 0,
    page_title: str | None = "Home",
    error: str | None = None,
    auth_state: str = "anonymous",
) -> CrawlResult:
    return CrawlResult(
        url=url,
        status_code=status_code,
        found_at=found_at,
        depth=depth,
        timestamp=timestamp,
        links_found_count=links_found_count,
        page_title=page_title,
        error=error,
        auth_state=auth_state,
    )


def _make_config(seed: str = "https://example.com/", depth: int | None = None) -> CrawlConfig:
    return CrawlConfig(seed_url=seed, depth=depth)


def _make_external(
    url: str = "https://evil.com/x",
    *,
    status_code: int | None = 200,
    page_title: str | None = "Evil",
    links_found: list[str] | None = None,
    error: str | None = None,
    found_at: list[str] | None = None,
) -> ExternalRef:
    return ExternalRef(
        url=url,
        status_code=status_code,
        page_title=page_title,
        links_found=list(links_found) if links_found is not None else [],
        error=error,
        found_at=list(found_at) if found_at is not None else ["https://example.com/"],
    )


def _make_asset(
    url: str = "https://cdn.example.com/x.js",
    *,
    resource_type: str = "script",
    found_at: list[str] | None = None,
) -> AssetRef:
    return AssetRef(
        url=url,
        resource_type=resource_type,
        found_at=list(found_at) if found_at is not None else ["https://example.com/"],
    )


class TestSchemaVersion:

    def test_schema_version_is_3(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["schema_version"] == 3
        assert parsed["schema_version"] == SCHEMA_VERSION
        assert isinstance(parsed["schema_version"], int)


class TestTopLevelExactly7Keys:

    def test_envelope_top_level_keys_exact_seven(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert set(parsed.keys()) == {
            "schema_version",
            "argus_version",
            "assets",
            "auth",
            "crawl",
            "external",
            "metadata",
        }
        assert len(parsed) == 7
        assert parsed["schema_version"] == 3

    def test_top_level_key_order(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert list(parsed.keys()) == [
            "schema_version",
            "argus_version",
            "assets",
            "auth",
            "crawl",
            "external",
            "metadata",
        ]

    def test_envelope_metadata(self, tmp_path: Path) -> None:
        cfg = _make_config(seed="https://example.com/start", depth=None)
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        reporter.on_result(_make_result(url="https://example.com/x"))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["argus_version"] == __version__
        assert parsed["metadata"]["seed_url"] == "https://example.com/start"
        assert parsed["crawl"]["depth"] is None
        assert ISO_Z_RE.match(parsed["metadata"]["started_at"]), parsed["metadata"]["started_at"]
        assert ISO_Z_RE.match(parsed["metadata"]["finished_at"]), parsed["metadata"]["finished_at"]
        assert parsed["crawl"]["total_count"] == 2
        assert parsed["crawl"]["total_count"] == len(parsed["crawl"]["results"])


class TestCrawlSection:

    def test_crawl_section_keys(self, tmp_path: Path) -> None:
        cfg = _make_config(depth=2)
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize(hit_max_pages=True)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert set(parsed["crawl"].keys()) == {
            "results",
            "total_count",
            "hit_max_pages",
            "depth",
            "max_pages",
        }
        assert parsed["crawl"]["depth"] == 2
        assert parsed["crawl"]["hit_max_pages"] is True
        assert parsed["crawl"]["max_pages"] == 1000

    def test_crawl_total_count_invariant(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        for i in range(3):
            reporter.on_result(_make_result(url=f"https://example.com/p{i}"))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["crawl"]["total_count"] == 3
        assert len(parsed["crawl"]["results"]) == 3


class TestMetadataSection:

    def test_metadata_six_fields_in_canonical_order(self, tmp_path: Path) -> None:
        cfg = _make_config(seed="https://example.com/")
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.set_metadata(
            seed_url_requested="https://example.com/",
            seed_url_effective="https://example.com/",
            scope_rebased=False,
        )
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert list(parsed["metadata"].keys()) == [
            "seed_url",
            "started_at",
            "finished_at",
            "seed_url_requested",
            "seed_url_effective",
            "scope_rebased",
        ]
        assert parsed["metadata"]["seed_url"] == "https://example.com/"
        assert parsed["metadata"]["seed_url_requested"] == "https://example.com/"
        assert parsed["metadata"]["seed_url_effective"] == "https://example.com/"
        assert parsed["metadata"]["scope_rebased"] is False
        assert ISO_Z_RE.match(parsed["metadata"]["started_at"])
        assert ISO_Z_RE.match(parsed["metadata"]["finished_at"])

    def test_metadata_present_with_default_no_rebase(self, tmp_path: Path) -> None:
        cfg = _make_config(seed="https://example.com/")
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.set_metadata(
            seed_url_requested="https://example.com/",
            seed_url_effective="https://example.com/",
            scope_rebased=False,
        )
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["metadata"]["seed_url_requested"] == "https://example.com/"
        assert parsed["metadata"]["seed_url_effective"] == "https://example.com/"
        assert parsed["metadata"]["scope_rebased"] is False

    def test_metadata_present_with_rebase(self, tmp_path: Path) -> None:
        cfg = _make_config(seed="https://owasp-juice.shop/")
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.set_metadata(
            seed_url_requested="https://owasp-juice.shop/",
            seed_url_effective="https://juice-shop.github.io/",
            scope_rebased=True,
        )
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["metadata"]["seed_url_requested"] == "https://owasp-juice.shop/"
        assert parsed["metadata"]["seed_url_effective"] == "https://juice-shop.github.io/"
        assert parsed["metadata"]["scope_rebased"] is True

    def test_metadata_initialized_before_any_goto(self, tmp_path: Path) -> None:
        cfg = _make_config(seed="https://example.com/")
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert set(parsed["metadata"].keys()) == {
            "seed_url",
            "started_at",
            "finished_at",
            "seed_url_requested",
            "seed_url_effective",
            "scope_rebased",
        }
        assert parsed["metadata"]["seed_url"] == "https://example.com/"
        assert parsed["metadata"]["seed_url_requested"] == "https://example.com/"
        assert parsed["metadata"]["seed_url_effective"] == "https://example.com/"
        assert parsed["metadata"]["scope_rebased"] is False


class TestAssetsExternalEmptyShape:

    def test_assets_empty_default(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"] == {"items": [], "count": 0}
        assert list(parsed["assets"].keys()) == ["items", "count"]

    def test_external_empty_default(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"] == {"items": [], "count": 0}
        assert list(parsed["external"].keys()) == ["items", "count"]


class TestSettersBehavior:

    def test_add_asset_appends_and_surfaces(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(
            AssetRef(
                url="https://cdn.example.com/app.js",
                resource_type="script",
                found_at=["https://example.com/"],
            )
        )
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["items"] == [
            {
                "url": "https://cdn.example.com/app.js",
                "resource_type": "script",
                "found_at": ["https://example.com/"],
            }
        ]
        assert parsed["assets"]["count"] == 1

    def test_add_external_appends_and_surfaces(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(ExternalRef(
            url="https://evil.com/x",
            status_code=200,
            page_title="Evil",
            links_found=["https://third/x"],
            error=None,
            found_at=["https://example.com/"],
        ))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["items"] == [{
            "url": "https://evil.com/x",
            "status_code": 200,
            "page_title": "Evil",
            "links_found": ["https://third/x"],
            "error": None,
            "found_at": ["https://example.com/"],
        }]
        assert parsed["external"]["count"] == 1

    def test_asdict_recursion_yields_plain_dicts(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(
            AssetRef(
                url="https://cdn.example.com/x.js",
                resource_type="script",
                found_at=["https://example.com/"],
            )
        )
        reporter.add_external(ExternalRef(
            url="https://evil.com/y",
            status_code=200,
            page_title="Evil",
            links_found=["https://third/y"],
            error=None,
            found_at=["https://example.com/"],
        ))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert isinstance(parsed["assets"]["items"][0], dict)
        assert not isinstance(parsed["assets"]["items"][0], AssetRef)
        assert isinstance(parsed["external"]["items"][0], dict)
        assert not isinstance(parsed["external"]["items"][0], ExternalRef)


class TestSetMetadataAllowlist:

    def test_set_metadata_rejects_seed_url(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        with pytest.raises(KeyError):
            reporter.set_metadata(seed_url="https://x.com/")

    def test_set_metadata_rejects_started_at(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        with pytest.raises(KeyError):
            reporter.set_metadata(started_at="2026-01-01T00:00:00Z")

    def test_set_metadata_rejects_finished_at(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        with pytest.raises(KeyError):
            reporter.set_metadata(finished_at="2026-01-01T00:00:00Z")

    def test_set_metadata_accepts_999_1_three(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.set_metadata(
            seed_url_requested="https://x.com/",
            seed_url_effective="https://y.com/",
            scope_rebased=True,
        )

    def test_set_metadata_accepts_external_hosts_skipped(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.set_metadata(external_hosts_skipped=["evil.com", "tracker.net"])
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["metadata"]["external_hosts_skipped"] == ["evil.com", "tracker.net"]


class TestOnResultStreaming:

    def test_on_result_prints_url(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result(url="https://example.com/about"))
        captured = capsys.readouterr()
        assert "https://example.com/about" in captured.out

    def test_print_order(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        urls = [
            "https://example.com/a",
            "https://example.com/b",
            "https://example.com/c",
        ]
        for u in urls:
            reporter.on_result(_make_result(url=u))
        out = capsys.readouterr().out
        idx = [out.find(u) for u in urls]
        assert all(i >= 0 for i in idx), idx
        assert idx == sorted(idx)

    def test_console_tty_pipe_color(self, tmp_path: Path) -> None:
        from rich.console import Console

        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        tty_buf = io.StringIO()
        reporter._console = Console(
            file=tty_buf, force_terminal=True, highlight=False, soft_wrap=True
        )
        reporter.on_result(_make_result(url="https://example.com/tty"))
        assert "\x1b[" in tty_buf.getvalue()

        reporter2 = Reporter(_make_config(), output_path=tmp_path / "r2.json")
        pipe_buf = io.StringIO()
        reporter2._console = Console(
            file=pipe_buf, force_terminal=False, highlight=False, soft_wrap=True
        )
        reporter2.on_result(_make_result(url="https://example.com/pipe"))
        assert "\x1b[" not in pipe_buf.getvalue()

    def test_error_row_format(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(
            _make_result(
                url="https://example.com/slow",
                status_code=None,
                error="timeout",
                page_title=None,
            )
        )
        out = capsys.readouterr().out
        assert "[ERR]" in out
        assert "(timeout)" in out

    def test_depth_indicator(self, tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result(url="https://example.com/deep", depth=2))
        out = capsys.readouterr().out
        assert "d=2" in out


class TestFinalizeWritesFile:

    def test_finalize_writes_file(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result())
        returned = reporter.finalize()
        assert returned == path
        assert path.exists()

    def test_finalize_overwrites(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        path.write_text("STALE_OVERSIZED" * 1000, encoding="utf-8")
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result())
        reporter.finalize()
        text = path.read_text(encoding="utf-8")
        json.loads(text)
        assert "STALE_OVERSIZED" not in text

    def test_json_tool_parseable(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result())
        reporter.on_result(
            _make_result(url="https://example.com/x", error="timeout", status_code=None)
        )
        reporter.finalize()
        json.loads(path.read_text(encoding="utf-8"))
        subprocess.run(
            [sys.executable, "-m", "json.tool", str(path)],
            check=True,
            capture_output=True,
        )


class TestResultsArray:

    def test_status_code_in_json(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result(status_code=200))
        reporter.on_result(
            _make_result(
                url="https://example.com/down",
                status_code=None,
                error="timeout",
                page_title=None,
            )
        )
        reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["crawl"]["results"][0]["status_code"] == 200
        assert parsed["crawl"]["results"][1]["status_code"] is None

    def test_found_at_in_json(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result(found_at=None))
        reporter.on_result(
            _make_result(url="https://example.com/child", found_at="https://example.com/")
        )
        reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["crawl"]["results"][0]["found_at"] is None
        assert parsed["crawl"]["results"][1]["found_at"] == "https://example.com/"

    def test_failed_entries_in_json(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        reporter.on_result(_make_result())
        reporter.on_result(
            _make_result(
                url="https://example.com/slow",
                status_code=None,
                error="timeout",
                page_title=None,
            )
        )
        reporter.on_result(
            _make_result(
                url="https://example.com/broken",
                status_code=None,
                error="PlaywrightError",
                page_title=None,
            )
        )
        reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert len(parsed["crawl"]["results"]) == 3
        assert parsed["crawl"]["results"][1]["error"] == "timeout"
        assert parsed["crawl"]["results"][2]["error"] == "PlaywrightError"

    def test_buffer_then_finalize(self, tmp_path: Path) -> None:
        path = tmp_path / "out.json"
        reporter = Reporter(_make_config(), output_path=path)
        for i in range(5):
            reporter.on_result(_make_result(url=f"https://example.com/{i}"))
            assert not path.exists()
        reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["crawl"]["total_count"] == 5
        assert len(parsed["crawl"]["results"]) == 5


class TestOutputPath:

    def test_default_output_path(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        reporter = Reporter(_make_config())
        reporter.on_result(_make_result())
        returned = reporter.finalize()
        expected = tmp_path / "argus-report.json"
        assert returned == expected
        assert expected.exists()

    def test_custom_output_path(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.chdir(tmp_path)
        custom = tmp_path / "custom.json"
        reporter = Reporter(_make_config(), output_path=custom)
        reporter.on_result(_make_result())
        returned = reporter.finalize()
        assert returned == custom
        assert custom.exists()
        assert not (tmp_path / "argus-report.json").exists()


class TestHitMaxPagesRoundTrip:

    def test_hit_max_pages_round_trip(self, tmp_path: Path) -> None:
        path_t = tmp_path / "t.json"
        reporter_t = Reporter(_make_config(), output_path=path_t)
        reporter_t.on_result(_make_result())
        reporter_t.finalize(hit_max_pages=True)
        parsed_t = json.loads(path_t.read_text(encoding="utf-8"))
        assert parsed_t["crawl"]["hit_max_pages"] is True

        path_f = tmp_path / "f.json"
        reporter_f = Reporter(_make_config(), output_path=path_f)
        reporter_f.on_result(_make_result())
        reporter_f.finalize()
        parsed_f = json.loads(path_f.read_text(encoding="utf-8"))
        assert parsed_f["crawl"]["hit_max_pages"] is False


class TestTotalCountProperty:

    def test_total_count_starts_at_zero(self, tmp_path: Path) -> None:
        cfg = CrawlConfig(seed_url="https://example.com", depth=None)
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        assert reporter.total_count == 0

    def test_total_count_increments_with_on_result(self, tmp_path: Path) -> None:
        cfg = CrawlConfig(seed_url="https://example.com", depth=None)
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        reporter.on_result(_make_result(url="https://example.com/a"))
        reporter.on_result(_make_result(url="https://example.com/b"))
        assert reporter.total_count == 2
        path = reporter.finalize(hit_max_pages=False)
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert (
            reporter.total_count
            == parsed["crawl"]["total_count"]
            == len(parsed["crawl"]["results"])
            == 2
        )

    def test_total_count_is_readonly(self, tmp_path: Path) -> None:
        cfg = CrawlConfig(seed_url="https://example.com", depth=None)
        reporter = Reporter(cfg, output_path=tmp_path / "r.json")
        with pytest.raises(AttributeError):
            reporter.total_count = 99


class TestAddAssetDedup:

    def test_add_asset_dedups_by_url(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(_make_asset(url="https://cdn/x.js", found_at=["https://a/"]))
        reporter.add_asset(_make_asset(url="https://cdn/x.js", found_at=["https://b/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["count"] == 1
        assert len(parsed["assets"]["items"]) == 1

    def test_add_asset_merges_found_at(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(_make_asset(url="https://cdn/x.js", found_at=["https://a/"]))
        reporter.add_asset(_make_asset(url="https://cdn/x.js", found_at=["https://b/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        item = parsed["assets"]["items"][0]
        assert item["found_at"] == ["https://a/", "https://b/"]

    def test_add_asset_preserves_first_resource_type(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(
            _make_asset(url="https://cdn/x", resource_type="script", found_at=["https://a/"])
        )
        reporter.add_asset(
            _make_asset(url="https://cdn/x", resource_type="fetch", found_at=["https://b/"])
        )
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["items"][0]["resource_type"] == "script"

    def test_add_asset_found_at_dedups_within_list(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(_make_asset(url="https://cdn/x", found_at=["https://a/"]))
        reporter.add_asset(_make_asset(url="https://cdn/x", found_at=["https://a/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["items"][0]["found_at"] == ["https://a/"]

    def test_assets_count_invariant(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(_make_asset(url="https://cdn/a", found_at=["https://p1/"]))
        reporter.add_asset(_make_asset(url="https://cdn/a", found_at=["https://p2/"]))
        reporter.add_asset(_make_asset(url="https://cdn/b", found_at=["https://p1/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["assets"]["count"] == 2
        assert parsed["assets"]["count"] == len(parsed["assets"]["items"])

    def test_assets_field_order(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_asset(
            _make_asset(url="https://cdn/x", resource_type="image", found_at=["https://a/"])
        )
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert list(parsed["assets"]["items"][0].keys()) == ["url", "resource_type", "found_at"]


class TestAddExternalDedup:

    def test_add_external_dedups_by_url(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://a/"]))
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://b/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["count"] == 1
        assert len(parsed["external"]["items"]) == 1

    def test_add_external_merges_found_at(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://a/"]))
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://b/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        item = parsed["external"]["items"][0]
        assert item["found_at"] == ["https://a/", "https://b/"]

    def test_add_external_preserves_first_status_code(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(
            _make_external(url="https://evil.com/x", status_code=200, found_at=["https://a/"])
        )
        reporter.add_external(
            _make_external(url="https://evil.com/x", status_code=404, found_at=["https://b/"])
        )
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["items"][0]["status_code"] == 200

    def test_add_external_found_at_dedups_within_list(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://a/"]))
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://a/"]))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["items"][0]["found_at"] == ["https://a/"]

    def test_externals_count_invariant(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(_make_external(url="https://evil.com/a", found_at=["https://p1/"]))
        reporter.add_external(
            _make_external(url="https://evil.com/a", found_at=["https://p2/"])
        )
        reporter.add_external(
            _make_external(url="https://evil.com/b", found_at=["https://p1/"])
        )
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["external"]["count"] == 2
        assert parsed["external"]["count"] == len(parsed["external"]["items"])

    def test_external_field_order(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_external(_make_external(
            url="https://evil.com/x",
            status_code=200,
            page_title="Evil",
            links_found=["https://third/y"],
            error=None,
            found_at=["https://a/"],
        ))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert list(parsed["external"]["items"][0].keys()) == [
            "url", "status_code", "page_title", "links_found", "error", "found_at"
        ]

    def test_externals_count_property(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        assert reporter.externals_count == 0
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://a/"]))
        assert reporter.externals_count == 1
        reporter.add_external(_make_external(url="https://evil.com/x", found_at=["https://b/"]))
        assert reporter.externals_count == 1


class TestSchema3:

    def test_schema_version_is_3(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["schema_version"] == 3
        assert SCHEMA_VERSION == 3

    def test_envelope_key_order(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert [k for k in parsed if k in {"assets", "auth", "crawl"}] == [
            "assets",
            "auth",
            "crawl",
        ]

    def test_auth_section_keys(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert list(parsed["auth"].keys()) == [
            "required",
            "authenticated_from",
            "events",
            "walls",
        ]

    def test_auth_section_default_shape(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["auth"] == {
            "required": False,
            "authenticated_from": None,
            "events": [],
            "walls": [],
        }

    def test_set_auth_required_flips_flag(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.set_auth_required(authenticated_from="https://x.com/dashboard")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["auth"]["required"] is True
        assert parsed["auth"]["authenticated_from"] == "https://x.com/dashboard"

    def test_add_auth_wall_appends(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_wall(url="https://x.com/login", reason="timeout")
        reporter.add_auth_wall(url="https://x.com/admin", reason="user_skip")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        walls = parsed["auth"]["walls"]
        assert len(walls) == 2
        assert walls[0]["url"] == "https://x.com/login"
        assert walls[0]["reason"] == "timeout"
        assert walls[1]["url"] == "https://x.com/admin"
        assert walls[1]["reason"] == "user_skip"

    def test_items_carry_auth_state(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.on_result(
            _make_result(url="https://x.com/private", auth_state="authenticated")
        )
        reporter.on_result(_make_result(url="https://x.com/about"))
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["crawl"]["results"][0]["auth_state"] == "authenticated"
        assert parsed["crawl"]["results"][1]["auth_state"] == "anonymous"


class TestAuthEvents:

    def test_event_uses_ts_key(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_event(event_type="wall_detected", url="https://x.com/login")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        event = parsed["auth"]["events"][0]
        assert "ts" in event
        assert "at" not in event

    def test_event_type_in_enum(self, tmp_path: Path) -> None:
        allowed = {
            "wall_detected",
            "human_resumed",
            "wall_timeout",
            "wall_skipped",
            "wall_likely",
        }
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_event(event_type="wall_detected", url="https://x.com/a")
        reporter.add_auth_event(event_type="human_resumed", url="https://x.com/b")
        reporter.add_auth_event(event_type="wall_likely", url="https://x.com/c")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        for ev in parsed["auth"]["events"]:
            assert ev["type"] in allowed

    def test_add_auth_event_appends_in_order(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_event(
            event_type="wall_detected", url="https://x.com/a", signal="password_input"
        )
        reporter.add_auth_event(event_type="human_resumed", url="https://x.com/a")
        reporter.add_auth_event(event_type="wall_timeout", url="https://x.com/b")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        events = parsed["auth"]["events"]
        assert len(events) == 3
        assert [ev["type"] for ev in events] == [
            "wall_detected",
            "human_resumed",
            "wall_timeout",
        ]
        for ev in events:
            assert set(ev.keys()) == {"ts", "type", "url", "signal"}

    def test_add_auth_event_signal_optional(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_event(event_type="wall_detected", url="https://x.com/a")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        assert parsed["auth"]["events"][0]["signal"] is None

    def test_add_auth_event_rejects_unknown_type(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        with pytest.raises(AssertionError):
            reporter.add_auth_event(event_type="bogus", url="https://x.com/a")

    def test_add_auth_event_accepts_all_five_taxonomy_types(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        for et in (
            "wall_detected",
            "human_resumed",
            "wall_timeout",
            "wall_skipped",
            "wall_likely",
        ):
            reporter.add_auth_event(event_type=et, url="https://x.com/a")

    def test_event_ts_is_iso8601(self, tmp_path: Path) -> None:
        reporter = Reporter(_make_config(), output_path=tmp_path / "r.json")
        reporter.add_auth_event(event_type="wall_detected", url="https://x.com/a")
        reporter.on_result(_make_result())
        path = reporter.finalize()
        parsed = json.loads(path.read_text(encoding="utf-8"))
        ts = parsed["auth"]["events"][0]["ts"]
        assert ts.endswith("Z")
        assert ISO_Z_RE.match(ts), ts
