from __future__ import annotations

from .analyzer import analyze_failures
from .db import conn, new_id
from .gate import MIN_SEQUENTIAL_CASES, TRAIN_MARGIN, run_gate
from .generator import apply_cooldown, generate_variants, log, record_train_delta
from .models import GateVerdict
from .runner import load_cases, load_prompt, open_manifest, per_case_scores, run_benchmark
from .stats import paired_deltas


def champion_id(category: str) -> str | None:
    with conn() as connection:
        row = connection.execute(
            "SELECT prompt_id FROM prompts WHERE category=? AND status='champion'", (category,)
        ).fetchone()
    return row["prompt_id"] if row else None


def open_proposals(category: str | None = None) -> list[dict]:
    """Proposals still waiting for a decision, oldest first.

    A proposal only shows that its prompt beat the champion of that time. Once another prompt
    is champion, that says nothing any more, so such proposals are left out.
    """
    with conn() as connection:
        rows = connection.execute(
            """SELECT p.* FROM promotions p JOIN prompts c ON c.prompt_id=p.old_champion AND c.status='champion'
            WHERE p.vault_confirmed IS NULL AND (? IS NULL OR p.category=?) ORDER BY p.created_at, p.rowid""",
            (category, category),
        ).fetchall()
    return [dict(row) for row in rows]


def close_proposal(category: str, candidate_id: str, confirmed: bool) -> None:
    with conn() as connection:
        connection.execute(
            "UPDATE promotions SET vault_confirmed=? WHERE category=? AND new_champion=? AND vault_confirmed IS NULL",
            (int(confirmed), category, candidate_id),
        )


def _average(scores: dict[str, float]) -> float:
    return sum(scores.values()) / len(scores) if scores else 0.0


async def nightly_cycle(backend, category: str = "extraction") -> GateVerdict | None:
    current = champion_id(category)
    if current is None:
        return None
    champion = load_prompt(current)
    train = load_cases(category, "train")
    if not train:
        return None
    holdout = len(load_cases(category, "holdout"))
    if holdout < MIN_SEQUENTIAL_CASES:
        # Every variant is tried only once, so don't spend good ideas before they can be judged.
        return GateVerdict(
            challenger_id="-", champion_id=champion.prompt_id, stage="holdout_size", promote=False, train_delta=0,
            note=f"Only {holdout} holdout cases; a promotion needs at least {MIN_SEQUENTIAL_CASES}",
        )
    champion_manifest = open_manifest(backend.model_tag, category, "train")
    await run_benchmark(backend, champion_manifest.run_id, champion, train)
    champion_scores = per_case_scores(champion_manifest.run_id, champion.prompt_id)
    themes = analyze_failures(category, champion.prompt_id, champion_manifest.run_id)
    variants, origins = generate_variants(champion, themes)
    if not variants:
        return GateVerdict(
            challenger_id="-", champion_id=champion.prompt_id, stage="generation",
            promote=False, train_delta=0, note="No novel variants were generated",
        )
    train_scores: dict[str, dict[str, float]] = {}
    for variant in variants:
        manifest = open_manifest(backend.model_tag, category, "train")
        await run_benchmark(backend, manifest.run_id, variant, train)
        train_scores[variant.prompt_id] = per_case_scores(manifest.run_id, variant.prompt_id)
        record_train_delta(variant.prompt_id, _average(train_scores[variant.prompt_id]) - _average(champion_scores))
    verdict = await run_gate(
        backend, category, champion.prompt_id,
        [variant.prompt_id for variant in variants],
        train_scores, champion_scores,
    )
    if verdict.promote:
        with conn() as connection:
            connection.execute(
                """INSERT INTO promotions(promotion_id,category,old_champion,new_champion,holdout_delta,ci_low,ci_high,vault_confirmed)
                VALUES(?,?,?,?,?,?,?,NULL)""",
                (
                    new_id("proposal"), category, champion.prompt_id, verdict.challenger_id,
                    verdict.holdout_delta, verdict.ci_low, verdict.ci_high,
                ),
            )
    else:
        apply_cooldown(verdict.challenger_id)

    # Credit every strategy with its own result. This is what thompson_pick learns from.
    for prompt_id, scores in train_scores.items():
        delta = _average(scores) - _average(champion_scores)
        if prompt_id != verdict.challenger_id:
            outcome = "beat_champion" if delta >= TRAIN_MARGIN else "no_gain"
        else:
            outcome = "review_pending" if verdict.promote else "rejected"
        origin = origins[prompt_id]
        log(category, origin.theme, origin.strategy, origin.module, outcome, delta)
    return verdict


def promote(category: str, prompt_id: str) -> None:
    """Make a prompt the champion. The server looks the champion up for every request, so a
    promotion or rollback from the command line reaches a running server at once."""
    with conn() as connection:
        candidate = connection.execute(
            "SELECT category FROM prompts WHERE prompt_id=?", (prompt_id,)
        ).fetchone()
        if candidate is None or candidate["category"] != category:
            raise KeyError("candidate does not exist in the requested category")
        # The prompt that has to go is decided on: a rollback must not leave its proposal open,
        # or it would get visitors, and perhaps the title, again.
        connection.execute(
            """UPDATE promotions SET vault_confirmed=0 WHERE category=? AND vault_confirmed IS NULL AND new_champion IN
            (SELECT prompt_id FROM prompts WHERE category=? AND status='champion' AND prompt_id!=?)""",
            (category, category, prompt_id),
        )
        connection.execute("UPDATE prompts SET status='retired' WHERE category=? AND status='champion'", (category,))
        connection.execute("UPDATE prompts SET status='champion' WHERE prompt_id=?", (prompt_id,))


async def vault_check(backend, category: str, champion_id: str, candidate_id: str) -> GateVerdict:
    """A regression guardrail on cases that nothing else has used. Vault data never chooses a candidate."""
    champion, candidate = load_prompt(champion_id), load_prompt(candidate_id)
    vault = load_cases(category, "vault")
    if not vault:
        return GateVerdict(
            challenger_id=candidate_id, champion_id=champion_id, stage="vault", promote=False,
            train_delta=0, note="There are no vault cases, so nothing was checked",
        )
    champion_manifest = open_manifest(backend.model_tag, category, "vault")
    candidate_manifest = open_manifest(backend.model_tag, category, "vault")
    await run_benchmark(backend, champion_manifest.run_id, champion, vault)
    await run_benchmark(backend, candidate_manifest.run_id, candidate, vault)
    old = per_case_scores(champion_manifest.run_id, champion_id)
    new = per_case_scores(candidate_manifest.run_id, candidate_id)
    deltas, wins, losses, ties = paired_deltas(old, new)
    delta = sum(deltas) / len(deltas)
    # The holdout already showed the gain. The vault only has to show that nothing got worse,
    # so an equal score passes (two perfect prompts are equal too).
    passed = delta >= 0
    with conn() as connection:
        connection.execute(
            "UPDATE promotions SET vault_confirmed=? WHERE category=? AND old_champion=? AND new_champion=?",
            (int(passed), category, champion_id, candidate_id),
        )
    return GateVerdict(
        challenger_id=candidate_id, champion_id=champion_id, stage="vault",
        promote=passed, train_delta=0,
        holdout_delta=delta, n_holdout=len(deltas), wins=wins, losses=losses, ties=ties,
        note="Vault regression check passed" if passed else "Vault regression detected; keep or restore the previous champion",
    )
