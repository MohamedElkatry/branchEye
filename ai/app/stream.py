"""Server-sent events for one assistant turn: progress while it works, then the finished answer."""

from __future__ import annotations

import queue
import threading
import time
from collections.abc import Callable, Iterator

from contracts.tools import ChatProgress, ChatResponse

Progress = Callable[[ChatProgress], None]
PING_S = 10.0  # a comment line this often, so proxies don't close a quiet connection


def events(
    answer: Callable[[Progress], ChatResponse],
    ping_s: float = PING_S,
    give_up_s: float | None = None,
    late: Callable[[], ChatResponse] | None = None,
) -> Iterator[str]:
    """`answer` runs in its own thread and must not raise. If the reader goes away it still ends, within the turn's
    deadline, and its result is dropped. With `give_up_s` and `late`, a turn that has not answered by then (it answers
    within its own deadline, so this is a second wall) ends the stream with `late()`; never a stream that hangs."""
    done: queue.SimpleQueue[ChatProgress | ChatResponse | None] = queue.SimpleQueue()

    def work() -> None:
        try:
            done.put(answer(done.put))
        finally:
            done.put(None)  # whatever happened, the stream ends

    threading.Thread(target=work, daemon=True, name="chat-stream").start()
    end = None if give_up_s is None or late is None else time.monotonic() + give_up_s
    while True:
        wait = ping_s if end is None else max(0.0, min(ping_s, end - time.monotonic()))
        try:
            item = done.get(timeout=wait)
        except queue.Empty:
            if end is not None and late is not None and time.monotonic() >= end:
                yield f"event: answer\ndata: {late().model_dump_json()}\n\n"
                return
            yield ": ping\n\n"
            continue
        if item is None:
            return
        name = "answer" if isinstance(item, ChatResponse) else "progress"
        yield f"event: {name}\ndata: {item.model_dump_json(exclude_none=name == 'progress')}\n\n"
