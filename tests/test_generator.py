"""Variants: which strategies are tried, what they may change, and which cases they may show."""
import asyncio
import json
import random

import pytest

from optimizer import generator
from optimizer.backends import MockLLM
from optimizer.cycle import nightly_cycle
from optimizer.db import conn
from optimizer.generator import (
    ADDITIONS, REPLACEMENTS, STRATEGIES, _mutate, _similar, apply_cooldown, find_best_few_shot_examples,
    generate_variants, log, record_train_delta, thompson_pick,
)
from optimizer.runner import load_cases, load_prompt, open_manifest, run_benchmark


class AlwaysRight:
    model_tag = "always-right"

    async def generate(self, prompt, case_input, expected, gen_params, priority=0, timing=None):
        return json.dumps(expected["json"])


def run_on(prompt, split):
    manifest = open_manifest("always-right", prompt.category, split)
    asyncio.run(run_benchmark(AlwaysRight(), manifest.run_id, prompt, load_cases(prompt.category, split)))


def test_examples_come_from_train_cases_only(champion_of):
    champion = load_prompt(champion_of("extraction"))
    run_on(champion, "holdout")
    run_on(champion, "vault")
    assert find_best_few_shot_examples("extraction", champion.prompt_id, limit=50) == []
    run_on(champion, "train")
    run_on(champion, "train")  # A second run must not offer the same case twice.
    examples = find_best_few_shot_examples("extraction", champion.prompt_id, limit=500)
    train = {json.dumps(case.input, sort_keys=True) for case in load_cases("extraction", "train") if case.difficulty != "routine"}
    assert {item["input"] for item in examples} == train
    assert len(examples) == len(train)


@pytest.mark.parametrize("category", ["extraction", "prompt_design"])
def test_every_change_fits_the_category(champion_of, category):
    champion = load_prompt(champion_of(category))
    words = "json object"
    for _ in range(40):
        for strategy in ("tighten_constraints", "restructure_format", "rewrite_role", "fresh_rewrite"):
            module, changed = _mutate(strategy, champion.modules, champion.prompt_id, category)
            assert changed.diff(champion.modules) == [module]
            if category == "prompt_design":
                assert words not in getattr(changed, module).lower()
    if category == "prompt_design":
        assert all("do not return json" in text.lower() for text in REPLACEMENTS[category]["format_instructions"])


def test_a_strategy_with_nothing_new_says_so(champion_of):
    champion = load_prompt(champion_of("extraction"))
    champion.modules.constraints += "\n" + "\n".join(ADDITIONS["extraction"])
    # It used to become another strategy silently, which then got the credit for it.
    assert _mutate("tighten_constraints", champion.modules, champion.prompt_id, "extraction") is None
    assert _mutate("crossover", champion.modules, champion.prompt_id, "extraction") is None
    assert _mutate("add_few_shot", champion.modules, champion.prompt_id, "extraction") is None


def test_crossover_takes_a_module_from_a_variant_that_did_better(champion_of):
    champion = load_prompt(champion_of("extraction"))
    variants, _ = generate_variants(champion, [], count=3)
    assert _mutate("crossover", champion.modules, champion.prompt_id, "extraction") is None  # Nothing is measured yet.
    record_train_delta(variants[0].prompt_id, 0.05)
    record_train_delta(variants[1].prompt_id, -0.05)
    for _ in range(20):
        module, changed = _mutate("crossover", champion.modules, champion.prompt_id, "extraction")
        assert getattr(changed, module) == getattr(variants[0].modules, module)
        assert changed.diff(champion.modules) == [module]
    apply_cooldown(variants[0].prompt_id)
    assert _mutate("crossover", champion.modules, champion.prompt_id, "extraction") is None


def test_a_strategy_that_works_is_picked_more_often():
    random.seed(3)
    for _ in range(30):
        log("extraction", "t", "rewrite_role", "role", "beat_champion", 0.1)
        for strategy in STRATEGIES:
            log("extraction", "t", strategy, "-", "generated")  # No result yet, so it says nothing.
            if strategy != "rewrite_role":
                log("extraction", "t", strategy, "-", "no_gain", 0.0)
    picks = [thompson_pick("extraction") for _ in range(200)]
    assert picks.count("rewrite_role") > 190


def test_a_deep_lineage_still_gets_new_variants_that_do_not_grow(champion_of):
    champion = load_prompt(champion_of("extraction"))
    champion.lineage_depth = generator.MAX_LINEAGE_DEPTH
    variants, origins = generate_variants(champion, [])
    assert len(variants) > 1
    assert {origins[variant.prompt_id].strategy for variant in variants} <= set(generator.REPLACING_STRATEGIES)


def test_a_small_edit_of_a_long_module_is_a_copy():
    text = " ".join(f"Rule {number}: be exact." for number in range(100))
    assert _similar(text, text + " Ok.")
    assert not _similar("Return JSON.", "Return JSON. Never invent a value.")


def test_a_cycle_credits_each_variant_to_its_strategy(champion_of):
    random.seed(1)
    verdict = asyncio.run(nightly_cycle(MockLLM(), "extraction"))
    with conn() as connection:
        made = connection.execute("SELECT strategy,module_touched FROM mutation_log WHERE gate_outcome='generated'").fetchall()
        judged = connection.execute(
            """SELECT strategy,module_touched,gate_outcome,train_delta FROM mutation_log
            WHERE gate_outcome IN ('beat_champion','no_gain','review_pending','rejected')"""
        ).fetchall()
        measured = connection.execute("SELECT COUNT(*) c FROM prompts WHERE train_delta IS NOT NULL").fetchone()["c"]
    assert sorted(map(tuple, made)) == sorted((row["strategy"], row["module_touched"]) for row in judged)
    assert all(row["strategy"] in STRATEGIES for row in judged)
    assert measured == len(judged) == len(made)
    decided = [row for row in judged if row["gate_outcome"] in ("review_pending", "rejected")]
    assert len(decided) == 1 and decided[0]["train_delta"] == pytest.approx(verdict.train_delta)


def test_no_variants_are_spent_before_they_can_be_judged():
    with conn() as connection:
        connection.execute("DELETE FROM benchmark_cases WHERE split='holdout' AND difficulty='routine'")
    verdict = asyncio.run(nightly_cycle(MockLLM(), "extraction"))
    with conn() as connection:
        assert connection.execute("SELECT COUNT(*) c FROM prompts WHERE status='candidate'").fetchone()["c"] == 0
    assert verdict.stage == "holdout_size"
