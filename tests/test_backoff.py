import pytest

from loco.backoff import Backoff

HUGE_RANDOM = 0xFFFFFFFF


def delay_for_failure(n, random):
    """The delay chosen for the n-th consecutive failure (n >= 1)."""
    backoff = Backoff()
    for _ in range(n - 1):
        backoff.next_delay_ms(HUGE_RANDOM)
    return backoff.next_delay_ms(random)


# [max(1 s, d / 2), d] with d = min(60 s, 1 s * 2 ** (n - 1)).
WINDOWS = [
    (1, 1000, 1000),
    (2, 1000, 2000),
    (3, 2000, 4000),
    (4, 4000, 8000),
    (5, 8000, 16000),
    (6, 16000, 32000),
    (7, 30000, 60000),
    (8, 30000, 60000),
    (50, 30000, 60000),
]


@pytest.mark.parametrize(("failure", "floor", "ceiling"), WINDOWS)
def test_nth_failure_waits_within_its_jitter_window(failure, floor, ceiling):
    span = ceiling - floor
    assert delay_for_failure(failure, 0) == floor
    assert delay_for_failure(failure, span) == ceiling
    assert delay_for_failure(failure, span + 1) == floor
    assert floor <= delay_for_failure(failure, HUGE_RANDOM) <= ceiling


def test_reset_starts_again_from_one_second():
    backoff = Backoff()
    for _ in range(5):
        backoff.next_delay_ms(HUGE_RANDOM)
    backoff.reset()
    assert backoff.next_delay_ms(HUGE_RANDOM) == 1000
    assert backoff.next_delay_ms(1000) == 2000


def test_long_failure_runs_stay_capped():
    backoff = Backoff()
    for n in range(1, 5001):
        delay = backoff.next_delay_ms((n * 2654435761) & 0xFFFFFFFF)
        assert (30000 if n >= 7 else 1000) <= delay <= 60000
    assert backoff.next_delay_ms(0) == 30000
    assert backoff.next_delay_ms(30000) == 60000
