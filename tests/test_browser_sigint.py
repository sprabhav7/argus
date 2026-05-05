from __future__ import annotations

import asyncio
import os
import signal
import sys
import textwrap
import time

import psutil
import pytest

HELPER_SCRIPT = textwrap.dedent(
    """
    import asyncio

    from argus.browser import BrowserManager
    from argus.models import CrawlConfig

    async def main():
        config = CrawlConfig(seed_url="https://example.com", depth=None)
        async with BrowserManager(config) as mgr:
            page = await mgr.new_page()
            # Print PID + ready marker so parent knows browser is up.
            print("READY", flush=True)
            # Sleep long enough that the parent will SIGINT us mid-flight.
            await asyncio.sleep(60)

    asyncio.run(main())
    """
).strip()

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
async def test_sigint_during_browser_leaves_no_zombie() -> None:
    child = await asyncio.create_subprocess_exec(
        sys.executable,
        "-c",
        HELPER_SCRIPT,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    try:
        line = await asyncio.wait_for(child.stdout.readline(), timeout=30.0)
        assert line.strip() == b"READY", f"helper did not print READY: got {line!r}"

        pre_kill = _chromium_descendants(child.pid)
        pre_kill_pids = [p.pid for p in pre_kill]
        assert pre_kill_pids, (
            "test environment did not launch any chromium descendants — "
            "BROWSER-02 cannot be meaningfully verified"
        )

        os.kill(child.pid, signal.SIGINT)

        rc = await asyncio.wait_for(child.wait(), timeout=30.0)
        assert rc == -2 or rc in (0, 130), f"unexpected child exit code: {rc}"

        deadline = time.monotonic() + 5.0
        survivors: list[int] = []
        while time.monotonic() < deadline:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            if not survivors:
                break
            non_zombies = []
            for pid in survivors:
                try:
                    if psutil.Process(pid).status() != psutil.STATUS_ZOMBIE:
                        non_zombies.append(pid)
                except psutil.NoSuchProcess:
                    pass
            if not non_zombies:
                break
            await asyncio.sleep(0.25)
        else:
            survivors = [pid for pid in pre_kill_pids if psutil.pid_exists(pid)]
            pytest.fail(f"BROWSER-02 violated: chromium PIDs survived SIGINT: {survivors}")
    finally:
        if child.returncode is None:
            child.kill()
            await child.wait()
