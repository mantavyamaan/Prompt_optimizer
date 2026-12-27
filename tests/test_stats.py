"""Checks for the sequential test that decides whether a challenger prompt is promoted."""
import math
import random
from statistics import fmean, variance

from optimizer.gate import MIN_SEQUENTIAL_CASES, SEQUENTIAL_BATCH_SIZE
from optimizer.stats import ALPHA, confidence_sequence

HOLDOUT_CASES = 100
RUNS = 1000


def gate_decision(deltas: list[float]) -> str:
    """Look after every batch, exactly as run_gate does, and stop at the first clear result."""
    for seen in range(SEQUENTIAL_BATCH_SIZE, len(deltas) + 1, SEQUENTIAL_BATCH_SIZE):
        stop, low, _ = confidence_sequence(deltas[:seen])
        if stop and seen >= MIN_SEQUENTIAL_CASES:
            return "promote" if low > 0 else "reject"
    return "undecided"


def share_promoted(draw) -> float:
    promoted = sum(gate_decision([draw() for _ in range(HOLDOUT_CASES)]) == "promote" for _ in range(RUNS))
    return promoted / RUNS


def test_radius_matches_the_normal_mixture_boundary():
    deltas = [0.2, -0.1, 0.3, 0.0, 0.1, -0.2, 0.25, 0.05] * 5
    n, var, tau_squared = len(deltas), variance(deltas), 0.01
    spread = var + n * tau_squared
    expected = math.sqrt(spread * (var / tau_squared) * math.log(spread / (ALPHA ** 2 * var))) / n
    _, low, high = confidence_sequence(deltas)
    assert math.isclose((high - low) / 2, expected, rel_tol=1e-9)
    assert math.isclose((high + low) / 2, fmean(deltas), abs_tol=1e-9)


def test_equal_prompts_are_rarely_promoted_despite_repeated_looks():
    rng = random.Random(7)
    ties_and_flips = share_promoted(lambda: rng.choice((-1, 0, 0, 0, 1)))
    small_differences = share_promoted(lambda: rng.uniform(-0.3, 0.3))
    assert ties_and_flips <= ALPHA
    assert small_differences <= ALPHA


def test_a_clearly_better_prompt_is_still_promoted():
    rng = random.Random(7)
    assert share_promoted(lambda: rng.uniform(-0.1, 0.5)) >= 0.95
