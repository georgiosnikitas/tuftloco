"""Exponential backoff with jitter (PicoLoco core/backoff)."""

BASE_DELAY_MS = 1000
MAX_DELAY_MS = 60000


class Backoff:
    def __init__(self):
        self.failures = 0

    def next_delay_ms(self, random):
        """The wait after one more failure: a random value between half the
        ceiling and the ceiling, which doubles from 1 s up to 60 s."""
        self.failures += 1
        ceiling = BASE_DELAY_MS
        doublings = 1
        while doublings < self.failures and ceiling < MAX_DELAY_MS:
            ceiling *= 2
            doublings += 1
        ceiling = min(ceiling, MAX_DELAY_MS)
        floor = max(ceiling // 2, BASE_DELAY_MS)
        return floor + random % (ceiling - floor + 1)

    def reset(self):
        self.failures = 0
