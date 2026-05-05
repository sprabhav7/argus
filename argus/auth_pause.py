"""Async-safe stdin readline with timeout"""

from __future__ import annotations

import asyncio
import concurrent.futures
import sys
import threading
import weakref

from argus.models import PauseTimeout

__all__ = ["PauseTimeout", "wait_for_user_resume"]


class _DaemonThreadPoolExecutor(concurrent.futures.ThreadPoolExecutor):
    def _adjust_thread_count(self) -> None:  # pragma: no cover - exercised at runtime
        # Spawn a single worker thread that is daemon=True. This mirrors
        # the stdlib body but forces daemon BEFORE thread.start() (the
        # daemon attribute cannot be set after start()).
        if self._idle_semaphore.acquire(timeout=0):
            return
        # Only spawn if we have capacity.
        num_threads = len(self._threads)
        if num_threads < self._max_workers:
            thread_name = f"{self._thread_name_prefix or 'argus-auth-stdin'}_{num_threads}"
            t = threading.Thread(
                name=thread_name,
                target=concurrent.futures.thread._worker,
                args=(
                    weakref.ref(self, concurrent.futures.thread._threads_queues.pop),
                    self._work_queue,
                    self._initializer,
                    self._initargs,
                ),
                daemon=True,
            )
            t.start()
            self._threads.add(t)
            concurrent.futures.thread._threads_queues[t] = self._work_queue


_STDIN_EXECUTOR: _DaemonThreadPoolExecutor | None = None
_STDIN_EXECUTOR_LOCK = threading.Lock()


def _get_executor() -> _DaemonThreadPoolExecutor:
    """Return the lazy module-level singleton stdin executor.

    Constructed on first call. Subsequent calls return the same instance.
    Thread-safe via a module-level lock so concurrent first-callers cannot
    create two executors.
    """
    global _STDIN_EXECUTOR
    if _STDIN_EXECUTOR is None:
        with _STDIN_EXECUTOR_LOCK:
            if _STDIN_EXECUTOR is None:
                # max_workers=4: in production a single auth-wall pause uses
                # one worker; the extra capacity exists so that an orphan
                # worker (still blocked on sys.stdin.readline after
                # asyncio.wait_for cancellation) does NOT starve a
                # subsequent prompt. Test suites that exercise the
                # timeout/cancellation path repeatedly need this headroom
                # because each cancelled readline leaves an orphan thread
                # that won't return until stdin yields. All workers are
                # daemon=True so they don't block process exit.
                _STDIN_EXECUTOR = _DaemonThreadPoolExecutor(
                    max_workers=4,
                    thread_name_prefix="argus-auth-stdin",
                )
    return _STDIN_EXECUTOR


async def wait_for_user_resume(timeout_s: float) -> None:
    loop = asyncio.get_running_loop()
    executor = _get_executor()
    try:
        line = await asyncio.wait_for(
            loop.run_in_executor(executor, sys.stdin.readline),
            timeout=timeout_s,
        )
    except TimeoutError as e:
        raise PauseTimeout(f"no user input within {timeout_s}s") from e
    # RESEARCH §"Edge case: piped stdin": readline returns "" on EOF.
    # Treat as timeout — refuse to resume without a real keystroke.
    if line == "":
        raise PauseTimeout("stdin EOF — refusing to resume without keypress")
