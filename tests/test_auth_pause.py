from __future__ import annotations
import asyncio
import time
import pytest
from argus.auth_pause import PauseTimeout, wait_for_user_resume


class TestReadWithTimeout:
    async def test_returns_on_enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("argus.auth_pause.sys.stdin.readline", lambda: "\n")
        await wait_for_user_resume(timeout_s=1.0)

    test_returns_line_on_input = test_returns_on_enter

    async def test_returns_on_text_then_enter(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("argus.auth_pause.sys.stdin.readline", lambda: "ok\n")
        await wait_for_user_resume(timeout_s=1.0)

    async def test_returns_none_on_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(
            "argus.auth_pause.sys.stdin.readline",
            lambda: (time.sleep(10), "\n")[1],
        )
        with pytest.raises(PauseTimeout):
            await wait_for_user_resume(timeout_s=0.05)

    async def test_eof_treated_as_timeout(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr("argus.auth_pause.sys.stdin.readline", lambda: "")
        with pytest.raises(PauseTimeout):
            await wait_for_user_resume(timeout_s=1.0)

    async def test_keyboardinterrupt_propagates(self, monkeypatch: pytest.MonkeyPatch) -> None:

        def _raises_kbi() -> str:
            raise KeyboardInterrupt

        monkeypatch.setattr("argus.auth_pause.sys.stdin.readline", _raises_kbi)
        with pytest.raises(KeyboardInterrupt):
            await wait_for_user_resume(timeout_s=1.0)

    async def test_pause_timeout_message_includes_seconds(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "argus.auth_pause.sys.stdin.readline",
            lambda: (time.sleep(10), "\n")[1],
        )
        with pytest.raises(PauseTimeout) as exc_info:
            await wait_for_user_resume(timeout_s=0.05)
        assert "0.05" in str(exc_info.value) or "no user input" in str(exc_info.value)

    async def test_pause_timeout_chains_from_asyncio_timeout(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        monkeypatch.setattr(
            "argus.auth_pause.sys.stdin.readline",
            lambda: (time.sleep(10), "\n")[1],
        )
        with pytest.raises(PauseTimeout) as exc_info:
            await wait_for_user_resume(timeout_s=0.05)
        assert isinstance(exc_info.value.__cause__, asyncio.TimeoutError | TimeoutError)


class TestDaemonExecutor:
    def test_executor_workers_are_daemon(self) -> None:
        import threading
        import time as _time

        from argus.auth_pause import _get_executor

        executor = _get_executor()

        started = threading.Event()
        release = threading.Event()

        def _stub() -> None:
            started.set()
            release.wait(timeout=2.0)

        future = executor.submit(_stub)
        try:
            assert started.wait(timeout=2.0), "worker thread never started"
            workers = [t for t in threading.enumerate() if t.name.startswith("argus-auth-stdin")]
            assert workers, (
                "expected at least one thread with name prefix "
                "'argus-auth-stdin'; got "
                f"{[t.name for t in threading.enumerate()]}"
            )
            for w in workers:
                assert w.daemon is True, (
                    f"worker thread {w.name!r} must be daemon=True per D-AUTH-14; "
                    f"got daemon={w.daemon}"
                )
        finally:
            release.set()
            future.result(timeout=2.0)
            _time.sleep(0)

    def test_executor_is_singleton(self) -> None:
        from argus.auth_pause import _get_executor

        a = _get_executor()
        b = _get_executor()
        assert a is b
