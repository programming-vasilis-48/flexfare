import random

import pytest

from flexfare.store.rate_limit import RateLimiter


class FakeClock:
    def __init__(self):
        self.t = 100.0
        self.sleeps = []

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.sleeps.append(s)
        self.t += s


def test_first_call_does_not_wait_then_waits_within_bounds():
    clock = FakeClock()
    rl = RateLimiter(2, 4, clock=clock, sleep=clock.sleep, rng=random.Random(1))
    assert rl.wait() == 0
    for _ in range(20):
        rl.wait()
    assert len(clock.sleeps) == 20
    assert all(2 <= s <= 4 for s in clock.sleeps)
    assert len({round(s, 6) for s in clock.sleeps}) > 1  # jitter


def test_no_wait_when_enough_time_passed():
    clock = FakeClock()
    rl = RateLimiter(2, 4, clock=clock, sleep=clock.sleep)
    rl.wait()
    clock.t += 10
    assert rl.wait() == 0
    assert clock.sleeps == []


def test_invalid_bounds():
    with pytest.raises(ValueError):
        RateLimiter(5, 1)
