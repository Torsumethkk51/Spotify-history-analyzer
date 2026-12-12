"""Run slow work in a thread and deliver the outcome on the GUI thread.

The worker thread NEVER touches widgets. It puts messages on a queue and the GUI
thread polls that queue with widget.after(), so all Tk calls stay on the main thread.
"""
from __future__ import annotations

import logging
import queue
import threading
from typing import Any, Callable

log = logging.getLogger(__name__)


class BackgroundTask:
    POLL_MS = 80

    def __init__(
        self,
        widget,
        work: Callable[[Callable[..., None]], Any],
        on_done: Callable[[Any], None],
        on_error: Callable[[BaseException], None],
        on_progress: Callable[..., None] | None = None,
    ) -> None:
        self._widget = widget
        self._work = work
        self._on_done = on_done
        self._on_error = on_error
        self._on_progress = on_progress
        self._queue: queue.Queue = queue.Queue()
        self._cancelled = False
        self._finished = False

    def start(self) -> "BackgroundTask":
        threading.Thread(target=self._run, name="background-task", daemon=True).start()
        self._poll()
        return self

    def cancel(self) -> None:
        """Ignore any result that arrives later (the thread itself cannot be killed)."""
        self._cancelled = True

    @property
    def running(self) -> bool:
        return not self._finished and not self._cancelled

    def _run(self) -> None:
        try:
            result = self._work(lambda *args: self._queue.put(("progress", args)))
            self._queue.put(("done", result))
        except BaseException as exc:  # reported to the GUI thread, never swallowed
            self._queue.put(("error", exc))

    def _poll(self) -> None:
        if self._cancelled:
            return
        try:
            while True:
                kind, payload = self._queue.get_nowait()
                if kind == "progress":
                    if self._on_progress:
                        self._on_progress(*payload)
                    continue
                self._finished = True
                (self._on_done if kind == "done" else self._on_error)(payload)
                return
        except queue.Empty:
            pass
        try:
            if self._widget.winfo_exists():
                self._widget.after(self.POLL_MS, self._poll)
        except Exception:  # window already destroyed
            self._cancelled = True
