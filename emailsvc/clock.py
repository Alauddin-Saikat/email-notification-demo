"""Clocks. SimClock lets tests and the demo run minutes of 'time' instantly."""
import time


class Clock:
    def now(self) -> float:
        return time.time()

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            time.sleep(seconds)


class SimClock(Clock):
    def __init__(self, start: float = 1_000_000.0):
        self.t = start
        self.start = start

    def now(self) -> float:
        return self.t

    def sleep(self, seconds: float) -> None:
        if seconds > 0:
            self.t += seconds
