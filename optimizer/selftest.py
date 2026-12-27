from __future__ import annotations

import asyncio
import json
import tempfile
from pathlib import Path

from . import db
from .backends import MockLLM
from .compiler import compiled_hash
from .cycle import champion_id as current_champion
from .gate import run_gate
from .generator import _persist
from .models import Prompt
from .runner import load_cases, load_prompt, open_manifest, per_case_scores, run_benchmark
from .seed import seed_all, seed_extraction
from .stats import ALPHA


def _variant(champion: Prompt, prompt_id: str, extra: str) -> str:
    """A child of the champion with one more line in its constraints."""
    modules = champion.modules.model_copy(update={"constraints": f"{champion.modules.constraints}\n{extra}"})
    _persist(Prompt(
        prompt_id=prompt_id, category=champion.category, modules=modules, gen_params=champion.gen_params,
        parent_id=champion.prompt_id, lineage_depth=1, mutation_note="self-test", compiled_hash=compiled_hash(modules),
    ))
    return prompt_id


async def aa_null_test(repetitions: int = 200) -> float:
    """Prompts that are no better than the champion must rarely pass the holdout test.

    Each repetition is a harmless edit: the mock model solves other cases with it, but not more of
    them. All of them are let through the train margin, because otherwise most would be stopped
    there and the test on the holdout, which gives the guarantee, would never run.
    """
    champion_id = current_champion("extraction")
    champion = load_prompt(champion_id)
    promoted = 0
    for index in range(repetitions):
        variant = _variant(champion, f"selftest-aa-{index}", f"Note {index}.")
        verdict = await run_gate(MockLLM(), "extraction", champion_id, [variant], {variant: {"train": 1.0}}, {"train": 0.0})
        promoted += verdict.promote
    rate = promoted / repetitions
    print(json.dumps({"test": "A/A null", "promotions": promoted, "repetitions": repetitions, "rate": rate, "pass": rate <= ALPHA}))
    return rate


async def planted_winner_test() -> bool:
    """Create a deliberately better candidate and confirm it reaches a review-eligible verdict."""
    champion_id = current_champion("extraction")
    champion = load_prompt(champion_id)
    winner = _variant(champion, "selftest-winner", "PLANTED_WINNER")
    train = load_cases("extraction", "train")
    scores = {}
    for prompt in (champion, load_prompt(winner)):
        manifest = open_manifest(MockLLM.model_tag, "extraction", "train")
        await run_benchmark(MockLLM(), manifest.run_id, prompt, train)
        scores[prompt.prompt_id] = per_case_scores(manifest.run_id, prompt.prompt_id)
    verdict = await run_gate(MockLLM(), "extraction", champion_id, [winner], {winner: scores[winner]}, scores[champion_id])
    print(json.dumps({"test": "planted winner", "stage": verdict.stage, "review_eligible": verdict.promote, "note": verdict.note,
                      "holdout_delta": round(verdict.holdout_delta or 0, 3), "cases": verdict.n_holdout, "pass": verdict.promote}))
    return verdict.promote


async def main() -> bool:
    """Both checks, in a database of their own, so that they leave nothing in yours."""
    before = db.DB_PATH
    with tempfile.TemporaryDirectory() as folder:
        db.DB_PATH = Path(folder) / "selftest.db"
        try:
            seed_all()
            # On the default 31 holdout cases only a gain of about 0.27 or more would be confirmed.
            # The planted gain is just that large, so it gets a larger set.
            seed_extraction(count=360)
            return await aa_null_test() <= ALPHA and await planted_winner_test()
        finally:
            db.DB_PATH = before


if __name__ == "__main__":
    raise SystemExit(0 if asyncio.run(main()) else 1)
