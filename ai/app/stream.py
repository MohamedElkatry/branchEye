"""Server-sent events for one assistant turn: progress while it works, then the finished answer."""

from __future__ import annotations

import queue
import threading
from collections.abc import Callable, Iterator

from contracts.tools import ChatProgress, ChatResponse

Progress = Callable[[ChatProgress], None]
PING_S = 10.0  # a comment line this often, so proxies don't close a quiet connection


def events(answer: Callable[[Progress], ChatResponse], ping_s: float = PING_S) -> Iterator[str]:
    """`answer` runs in its own thread and must not raise. If the reader goes away it still ends, within the turn's
    deadline, and its result is dropped."""
    done: queue.SimpleQueue[ChatProgress | ChatResponse | None] = queue.SimpleQueue()

    def work() -> None:
        try:
            done.put(answer(done.put))
        finally:
            done.put(None)  # whatever happened, the stream ends

    threading.Thread(target=work, daemon=True, name="chat-stream").start()
    while True:
        try:
            item = done.get(timeout=ping_s)
        except queue.Empty:
            yield ": ping\n\n"
            continue
        if item is None:
            return
        name = "answer" if isinstance(item, ChatResponse) else "progress"
        yield f"event: {name}\ndata: {item.model_dump_json(exclude_none=name == 'progress')}\n\n"
