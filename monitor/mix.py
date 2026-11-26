from collections.abc import Iterable


MIN_SAMPLE = -128
MAX_SAMPLE = 127


def mix_samples(samples: Iterable[int]) -> int:
    exact_sum = sum(samples)
    return max(MIN_SAMPLE, min(MAX_SAMPLE, exact_sum))
