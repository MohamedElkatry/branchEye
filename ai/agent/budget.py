"""One time budget per assistant turn (plan ASSISTANT_AGENTS.md G1).

The chat gateway allows 60 s per turn; the turn gets 45 s. Every LLM and .NET call is given only what is left,
minus a reserve for writing the answer, and no call starts once less than `floor` seconds would be usable.
"""

from __future__ import annotations

import time
from collections.abc import Callable


class TurnBudget:
    def __init__(
        self,
        seconds: float,
        *,
        reserve: float = 2.0,
        floor: float = 1.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.clock = clock
        self.started = clock()
        self.deadline = self.started + seconds
        self.reserve = reserve
        self.floor = floor

    def remaining(self) -> float:
        return self.deadline - self.clock()

    def call_limit(self, cap: float) -> float | None:
        """Seconds the next call may take (at most `cap`), or None when no call should start."""
        usable = self.remaining() - self.reserve
        if usable < self.floor:
            return None
        return min(cap, usable)

    def share(self, seconds: float) -> TurnBudget:
        """A part of this budget for one specialist: never more than what is left before the reserve."""
        return TurnBudget(
            min(seconds, self.remaining() - self.reserve), reserve=0.0, floor=self.floor, clock=self.clock
        )

    def elapsed_ms(self) -> int:
        return int((self.clock() - self.started) * 1000)
