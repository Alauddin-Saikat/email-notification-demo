import random


def backoff_delay(attempt, base=2.0, cap=120.0, rng=random):
    """Exponential backoff with jitter: base * 2^(attempt-1), capped.
    Half is fixed, half is random, so many failed jobs do not retry at the
    same instant (the 'thundering herd')."""
    ceiling = min(cap, base * 2 ** (attempt - 1))
    return ceiling / 2 + rng.uniform(0, ceiling / 2)
