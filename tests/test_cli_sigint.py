from __future__ import annotations

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import psutil
import pytest

_CHROMIUM_PROCESS_NAMES: tuple[str, ...] = (
    "chrome",
    "chromium",
    "Chromium",
    "Chromium Helper",
    "Google Chrome",
)


def _chromium_descendants(parent_pid: int) -> list[psutil.Process]:
    try:
        parent = psutil.Process(parent_pid)
    except psutil.NoSuchProcess:
        return []
    return [
        p
        for p in parent.children(recursive=True)
        if any(n.lower() in p.name().lower() for n in _CHROMIUM_PROCESS_NAMES)
    ]


@pytest.mark.smoke
def test_cli_sigint_no_zombie(
    local_http_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "argus",
            "--url",
            f"{local_http_server}/site-a/index",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
    )
    try:
        first_line = proc.stdout.readline()
        assert first_line, (
            f"no stdout before SIGINT; "
            f"stderr_so_far={proc.stderr.read() if proc.stderr else '<none>'!r}"
        )

        pre_kill = _chromium_descendants(proc.pid)
        pre_kill_pids = [p.pid for p in pre_kill]
        assert pre_kill_pids, (
            "test environment did not launch any chromium descendants — "
            "BROWSER-02 cannot be meaningfully verified through CLI"
        )

        proc.send_signal(signal.SIGINT)
        rc = proc.wait(timeout=15)
        assert rc in (0, 130, -signal.SIGINT), f"unexpected CLI exit code: {rc}"

        deadline = time.monotonic() + 5.0
        survivors: list[int] = []
        while time.monotonic() < deadline:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            if not survivors:
                break
            non_zombies: list[int] = []
            for pid in survivors:
                try:
                    if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                        non_zombies.append(pid)
                except psutil.NoSuchProcess:
                    pass
            if not non_zombies:
                break
            time.sleep(0.25)
        else:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            pytest.fail(
                f"BROWSER-02 violated through CLI: chromium PIDs survived SIGINT: {survivors}"
            )
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()


@pytest.mark.smoke
def test_cli_sigint_no_zombie_process_group(
    local_http_server: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "argus",
            "--url",
            f"{local_http_server}/site-a/index",
        ],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        bufsize=1,
        preexec_fn=os.setsid,
    )
    try:
        first_line = proc.stdout.readline()
        assert first_line, (
            f"no stdout before SIGINT; "
            f"stderr_so_far={proc.stderr.read() if proc.stderr else '<none>'!r}"
        )

        pre_kill = _chromium_descendants(proc.pid)
        pre_kill_pids = [p.pid for p in pre_kill]
        assert pre_kill_pids, (
            "test environment did not launch any chromium descendants — "
            "BROWSER-02 cannot be meaningfully verified through CLI"
        )

        os.killpg(proc.pid, signal.SIGINT)
        rc = proc.wait(timeout=15)
        assert rc in (0, 130, -signal.SIGINT), (
            f"unexpected CLI exit code: {rc}; "
            f"stderr_tail={(proc.stderr.read() if proc.stderr else '')[-2000:]!r}"
        )

        deadline = time.monotonic() + 5.0
        survivors: list[int] = []
        while time.monotonic() < deadline:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            if not survivors:
                break
            non_zombies: list[int] = []
            for pid in survivors:
                try:
                    if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                        non_zombies.append(pid)
                except psutil.NoSuchProcess:
                    pass
            if not non_zombies:
                break
            time.sleep(0.25)
        else:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            pytest.fail(
                f"BROWSER-02 violated through CLI (process-group SIGINT): "
                f"chromium PIDs survived: {survivors}"
            )
    finally:
        if proc.poll() is None:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            proc.kill()
            proc.wait()
