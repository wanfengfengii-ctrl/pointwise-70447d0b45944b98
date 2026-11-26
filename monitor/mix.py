from collections.abc import Iterable


MIN_SAMPLE = -128
MAX_SAMPLE = 127


def mix_samples(samples: Iterable[int]) -> int:
    exact_sum = sum(samples)
    return max(MIN_SAMPLE, min(MAX_SAMPLE, exact_sum))


def outcome_bounds(others: int, lower: int, upper: int) -> tuple[int, int]:
    """Smallest and largest mixed results when one sample ranges over [lower, upper].

    ``mix_samples`` clamps once at the end and is non-decreasing in its sum, so the
    endpoints decide the whole closed interval.
    """
    return mix_samples([others, lower]), mix_samples([others, upper])


def outcome_is_fixed(others: int, lower: int, upper: int) -> bool:
    smallest, largest = outcome_bounds(others, lower, upper)
    return smallest == largest
