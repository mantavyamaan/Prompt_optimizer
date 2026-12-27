from __future__ import annotations

import hashlib
import json
from statistics import fmean, quantiles, variance

from .db import conn
from .models import BenchmarkCase, Difficulty, GateVerdict
from .runner import find_completed_run, load_cases, load_prompt, open_manifest, per_case_scores, run_benchmark
from .stats import confidence_sequence, minimum_detectable_effect, paired_deltas, sign_test

TRAIN_MARGIN = 0.03
FORMAT_SLACK = 0.01
ADVERSARIAL_SLACK = 0.02
P95_LATENCY_BUDGET_MS = 30_000
MIN_SEQUENTIAL_CASES = 20
# Batch size for the sequential stopping test — balances statistical freshness with speed.
SEQUENTIAL_BATCH_SIZE = 5
# The metric that says "the answer has the right form", per category.
FORMAT_METRICS = {"format_valid", "no_direct_answer"}


def _average(scores: dict[str, float]) -> float:
    return fmean(scores.values()) if scores else 0.0


def _mean(values: list[float]) -> float:
    return fmean(values) if values else 0.0


def in_test_order(cases: list[BenchmarkCase], challenger_id: str) -> list[BenchmarkCase]:
    """Shuffle the holdout, differently for each challenger but the same on every rerun.

    The sequential test may stop after any batch, so every batch has to look like the whole
    set. Sorted by difficulty, an early stop would have judged the hardest cases only.
    """
    return sorted(cases, key=lambda case: hashlib.sha256(f"{challenger_id}:{case.case_id}".encode()).digest())


def _fence_stats(run_id: str, prompt_id: str, seen: set[str], adversarial: set[str]) -> tuple[float, float, float]:
    """Format and latency over the cases seen, and the primary score on the adversarial ones."""
    with conn() as connection:
        rows = connection.execute(
            "SELECT case_id,metrics,latency_ms FROM eval_results WHERE run_id=? AND prompt_id=?",
            (run_id, prompt_id),
        ).fetchall()
    formats: list[float] = []
    attacks: list[float] = []
    latencies: list[float] = []
    for row in rows:
        metrics = json.loads(row["metrics"])
        if row["case_id"] in seen:
            latencies.append(row["latency_ms"])
            formats.extend(item["score"] for item in metrics if item["name"] in FORMAT_METRICS)
        if row["case_id"] in adversarial:
            attacks.extend(item["score"] for item in metrics if item["name"].startswith("primary:"))
    p95 = quantiles(latencies, n=20)[18] if len(latencies) >= 20 else max(latencies, default=0)
    return _mean(formats), _mean(attacks), p95


async def run_gate(
    backend,
    category: str,
    champion_id: str,
    candidate_ids: list[str],
    train_scores: dict[str, dict[str, float]],
    champion_train: dict[str, float],
) -> GateVerdict:
    if not candidate_ids:
        return GateVerdict(challenger_id="-", champion_id=champion_id, stage="no_candidate", promote=False,
                           train_delta=0, note="No valid candidates generated")

    challenger_id = max(candidate_ids, key=lambda item: _average(train_scores[item]))
    train_delta = _average(train_scores[challenger_id]) - _average(champion_train)
    if train_delta < TRAIN_MARGIN:
        return GateVerdict(challenger_id=challenger_id, champion_id=champion_id, stage="train_margin",
                           promote=False, train_delta=train_delta,
                           note=f"Best train delta {train_delta:+.3f} did not earn a holdout evaluation")

    champion, challenger = load_prompt(champion_id), load_prompt(challenger_id)
    holdout = in_test_order(load_cases(category, "holdout"), challenger_id)
    if len(holdout) < MIN_SEQUENTIAL_CASES:
        return GateVerdict(challenger_id=challenger_id, champion_id=champion_id, stage="holdout_size",
                           promote=False, train_delta=train_delta,
                           note=f"Only {len(holdout)} holdout cases; a promotion needs at least {MIN_SEQUENTIAL_CASES}")

    # Benchmark champion on the full holdout (reuse the cached run if cases and scoring are unchanged).
    champion_run = find_completed_run(champion_id, backend.model_tag, category, "holdout")
    if champion_run is None:
        champion_run = open_manifest(backend.model_tag, category, "holdout").run_id
        await run_benchmark(backend, champion_run, champion, holdout)
    champion_scores = per_case_scores(champion_run, champion_id)

    # Benchmark the challenger in batches, and stop as soon as the result is clear either way.
    challenger_run = open_manifest(backend.model_tag, category, "holdout").run_id
    seen: list[BenchmarkCase] = []
    deltas: list[float] = []
    stop, low, high = False, -1.0, 1.0
    for batch_start in range(0, len(holdout), SEQUENTIAL_BATCH_SIZE):
        batch = holdout[batch_start: batch_start + SEQUENTIAL_BATCH_SIZE]
        await run_benchmark(backend, challenger_run, challenger, batch)
        seen.extend(batch)
        challenger_scores = per_case_scores(challenger_run, challenger_id)
        deltas = [challenger_scores[case.case_id] - champion_scores[case.case_id] for case in seen]
        stop, low, high = confidence_sequence(deltas)
        if stop and len(seen) >= MIN_SEQUENTIAL_CASES:
            break

    # The verdict describes the cases that were run. The ones skipped by an early stop count
    # neither for nor against the challenger.
    better = stop and low > 0
    seen_ids = {case.case_id for case in seen}
    _, wins, losses, ties = paired_deltas(
        {case_id: champion_scores[case_id] for case_id in seen_ids},
        {case_id: challenger_scores[case_id] for case_id in seen_ids},
    )

    # Fences compare both prompts on the same cases. A challenger that is about to pass is
    # checked on every adversarial case, also on those that the early stop skipped.
    adversarial = {case.case_id for case in holdout if case.difficulty == Difficulty.ADVERSARIAL}
    if better:
        await run_benchmark(backend, challenger_run, challenger,
                            [case for case in holdout if case.case_id in adversarial - seen_ids])
    else:
        adversarial &= seen_ids
    champion_fmt, champion_adv, _ = _fence_stats(champion_run, champion_id, seen_ids, adversarial)
    challenger_fmt, challenger_adv, p95 = _fence_stats(challenger_run, challenger_id, seen_ids, adversarial)
    fences: list[str] = []
    if challenger_fmt < champion_fmt - FORMAT_SLACK:
        fences.append(f"format validity fell from {champion_fmt:.3f} to {challenger_fmt:.3f}")
    if challenger_adv < champion_adv - ADVERSARIAL_SLACK:
        fences.append(f"adversarial score fell from {champion_adv:.3f} to {challenger_adv:.3f}")
    if p95 > P95_LATENCY_BUDGET_MS:
        fences.append(f"p95 latency {p95:.0f}ms exceeds budget")

    promote = better and not fences
    if promote:
        note = "Eligible for human review"
    elif better:
        note = "Better on the holdout, but a hard fence failed"
    elif stop:
        note = "Clearly worse on the holdout"
    else:
        note = "Confidence sequence did not establish improvement"
    return GateVerdict(
        challenger_id=challenger_id, champion_id=champion_id,
        stage="fence" if fences else "sequential",
        promote=promote, train_delta=train_delta, holdout_delta=_mean(deltas),
        ci_low=low, ci_high=high, n_holdout=len(deltas), wins=wins,
        losses=losses, ties=ties,
        sign_test_p=sign_test(wins, losses),
        mde=minimum_detectable_effect(len(deltas), variance(deltas)),
        fence_failures=fences,
        note=note,
    )
