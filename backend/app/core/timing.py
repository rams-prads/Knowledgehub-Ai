"""Stage timings for one question, so slow answers can be measured.

A Timer is passed along explicitly (not through a context variable),
because a streamed answer runs over several threads. Each stage adds its
milliseconds; events record what happened when (a model failing, the
first word of the answer arriving).
"""

import time


class Timer:

    def __init__(self):

        self.started = time.perf_counter()
        self.stages: dict[str, float] = {}
        self.events: list[dict] = []
        self.notes: dict = {}

    def now_ms(self) -> float:

        return (time.perf_counter() - self.started) * 1000

    def add(self, stage: str, since: float) -> float:
        """Add the time from `since` (a perf_counter value) to `stage` and
        return the current perf_counter value, so stages can be chained."""

        now = time.perf_counter()
        self.stages[stage] = self.stages.get(stage, 0.0) + (now - since) * 1000

        return now

    def event(self, name: str, **details):

        self.events.append({"at_ms": round(self.now_ms()), "event": name, **details})

    def note(self, key: str, value):

        self.notes[key] = value

    def as_dict(self) -> dict:

        return {
            "total_ms": round(self.now_ms()),
            "stages_ms": {name: round(value) for name, value in self.stages.items()},
            "events": self.events,
            **self.notes,
        }


def clock() -> float:

    return time.perf_counter()
