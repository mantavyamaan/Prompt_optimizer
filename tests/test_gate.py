"""The gate: what it counts, in which order it looks, and when it must not decide."""
import asyncio
import json
import math
from collections import Counter

import pytest

from optimizer import gate
from optimizer.compiler import compiled_hash
from optimizer.db import conn
from optimizer.generator import _persist
from optimizer.models import Prompt
from optimizer.runner import load_cases, load_prompt
from optimizer.stats import minimum_detectable_effect


class Rules:
    """A model that solves a case when the rule for that prompt says so."""

    model_tag = "rules"

    def __init__(self, champion, challenger):
        self.champion, self.challenger, self.asked = champion, challenger, Counter()

    async def generate(self, prompt, case_input, expected, gen_params, priority=0, timing=None):
        who = "challenger" if "CHALLENGER" in prompt else "champion"
        self.asked[who] += 1
        solved = getattr(self, who)(case_input["text"])
        return json.dumps(expected["json"]) if solved else "{}"


def judge(champion_id, model):
    modules = load_prompt(champion_id).modules.model_copy()
    modules.constraints += " CHALLENGER"
    _persist(Prompt(prompt_id="challenger", category="extraction", modules=modules, compiled_hash=compiled_hash(modules)))
    return asyncio.run(gate.run_gate(
        model, "extraction", champion_id, ["challenger"], {"challenger": {"a": 1.0}}, {"a": 0.0},
    ))


def is_attack(text):
    return not text.rstrip(".").endswith(tuple("0123456789"))


def test_cases_skipped_by_an_early_stop_are_not_counted_as_lost(champion_of):
    model = Rules(champion=lambda text: False, challenger=lambda text: True)
    verdict = judge(champion_of("extraction"), model)
    assert verdict.promote
    assert verdict.n_holdout == gate.MIN_SEQUENTIAL_CASES < len(load_cases("extraction", "holdout"))
    assert verdict.holdout_delta == 1.0
    assert (verdict.wins, verdict.losses, verdict.ties) == (verdict.n_holdout, 0, 0)
    assert verdict.ci_low <= verdict.holdout_delta <= verdict.ci_high


def test_a_clearly_worse_challenger_stops_early(champion_of):
    model = Rules(champion=lambda text: True, challenger=lambda text: False)
    verdict = judge(champion_of("extraction"), model)
    assert not verdict.promote
    assert model.asked["challenger"] == gate.MIN_SEQUENTIAL_CASES
    assert verdict.holdout_delta == -1.0


def test_every_batch_mixes_the_difficulties():
    # load_cases sorts by difficulty, so without a shuffle the first 20 of 100 cases would be of one kind.
    from optimizer.seed import seed_extraction
    seed_extraction(count=360)
    holdout = load_cases("extraction", "holdout")
    assert len({case.difficulty for case in holdout[:10]}) == 1
    shuffled = gate.in_test_order(holdout, "challenger")
    assert sorted(case.case_id for case in shuffled) == sorted(case.case_id for case in holdout)
    assert len({case.difficulty for case in shuffled[:20]}) == 3
    assert shuffled == gate.in_test_order(holdout, "challenger")
    assert shuffled != gate.in_test_order(holdout, "another")


def test_a_winner_that_fails_on_attacks_is_held_back(champion_of):
    model = Rules(champion=is_attack, challenger=lambda text: not is_attack(text))
    verdict = judge(champion_of("extraction"), model)
    assert not verdict.promote
    assert verdict.stage == "fence"
    assert "adversarial score fell from 1.000 to 0.000" in verdict.fence_failures


def test_too_few_holdout_cases_decide_nothing(champion_of):
    with conn() as connection:
        connection.execute("DELETE FROM benchmark_cases WHERE split='holdout' AND difficulty='routine'")
    model = Rules(champion=lambda text: False, challenger=lambda text: True)
    verdict = judge(champion_of("extraction"), model)
    assert not verdict.promote
    assert verdict.stage == "holdout_size"
    assert not model.asked


def test_minimum_detectable_effect_is_for_paired_cases():
    # (1.95996 + 0.84162) * sqrt(0.25 / 100)
    assert math.isclose(minimum_detectable_effect(100, 0.25), 0.140079, abs_tol=1e-5)
    assert minimum_detectable_effect(0, 0.25) == math.inf


@pytest.mark.parametrize("category", ["extraction", "prompt_design"])
def test_each_category_has_a_form_metric(category):
    from optimizer.evaluators import EVALUATORS
    from optimizer.models import BenchmarkCase
    case = BenchmarkCase(case_id="x", category=category, input={"text": "t"}, difficulty="hard", split="train")
    names = {metric(case, "text").name for metric in EVALUATORS[category]}
    assert len(names & gate.FORMAT_METRICS) == 1
