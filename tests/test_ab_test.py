"""From a proposal to a new champion: ratings, the vault, promotions and rollbacks."""
import asyncio
import json

import pytest

import auto_evolve
from optimizer import serve
from optimizer.compiler import compiled_hash
from optimizer.cycle import champion_id, open_proposals, promote, vault_check
from optimizer.db import conn, new_id
from optimizer.generator import _persist
from optimizer.models import Prompt
from optimizer.runner import load_prompt

CATEGORY = "prompt_design"


class Model:
    """Writes a full prompt, or a bare one for the prompts named in `weak`."""

    model_tag = "ab"

    def __init__(self, weak=()):
        self.weak = weak

    async def generate(self, prompt, case_input, expected, gen_params, priority=0, timing=None):
        return "no" if any(name in prompt for name in self.weak) else "Copy-ready prompt\n```\nYou are an expert.\n```"


def add_vault_cases(count=6):
    with conn() as connection:
        for index in range(count):
            connection.execute(
                "INSERT INTO benchmark_cases(case_id,category,input,expected,difficulty,split) VALUES(?,?,?,?,'hard','vault')",
                (f"v{index}", CATEGORY, json.dumps({"text": f"idea {index}"}), "{}"),
            )


def propose(name, old=None):
    old = old or champion_id(CATEGORY)
    modules = load_prompt(old).modules.model_copy()
    modules.role += f" {name}"
    _persist(Prompt(prompt_id=name, category=CATEGORY, modules=modules, parent_id=old, compiled_hash=compiled_hash(modules)))
    with conn() as connection:
        connection.execute(
            "INSERT INTO promotions(promotion_id,category,old_champion,new_champion,holdout_delta,ci_low,ci_high) VALUES(?,?,?,?,.1,.05,.2)",
            (new_id("proposal"), CATEGORY, old, name),
        )


def rate(prompt_id, *scores, trace=None):
    with conn() as connection:
        for score in scores:
            connection.execute(
                "INSERT INTO feedback(feedback_id,trace_id,prompt_id,signal) VALUES(?,?,?,?)",
                (new_id("feedback"), trace or new_id("trace"), prompt_id, f"score:{score}"),
            )


def decide(model=None):
    asyncio.run(auto_evolve.check_ab_test(CATEGORY, model or Model()))
    return champion_id(CATEGORY)


def test_a_candidate_must_also_match_the_champion():
    add_vault_cases()
    old = champion_id(CATEGORY)
    propose("CANDIDATE")
    rate("CANDIDATE", 86, 87, 88, 86, 87)
    assert decide() == old  # The champion has no ratings yet, so there is nothing to compare with.
    rate(old, 95, 96, 94, 95, 95)
    assert decide() == old  # Above 85, but people like the champion better.
    rate("CANDIDATE", *[100] * 10)
    assert decide() == "CANDIDATE"
    assert open_proposals(CATEGORY) == []


def test_rating_one_answer_again_is_not_a_second_rating():
    add_vault_cases()
    old = champion_id(CATEGORY)
    propose("CANDIDATE")
    rate(old, 60, 60, 60, 60, 60)
    rate("CANDIDATE", 100, 100, 100, 100, 90, trace="same answer")
    assert decide() == old
    assert auto_evolve.ratings_since("CANDIDATE", "") == [90]


def test_a_candidate_that_fails_in_the_vault_is_not_promoted():
    add_vault_cases()
    old = champion_id(CATEGORY)
    propose("CANDIDATE")
    rate(old, *[60] * 5)
    rate("CANDIDATE", *[95] * 5)
    assert decide(Model(weak=["CANDIDATE"])) == old
    assert open_proposals(CATEGORY) == []


def test_a_test_ends_and_the_next_one_gets_its_turn():
    old = champion_id(CATEGORY)
    propose("FIRST")
    propose("SECOND")
    assert [item["new_champion"] for item in open_proposals(CATEGORY)] == ["FIRST", "SECOND"]
    rate(old, *[80] * 5)
    rate("FIRST", *[70] * auto_evolve.MAX_RATINGS)
    assert decide() == old
    assert [item["new_champion"] for item in open_proposals(CATEGORY)] == ["SECOND"]


def test_a_new_champion_makes_older_proposals_worthless():
    old = champion_id(CATEGORY)
    propose("FIRST")
    propose("SECOND")
    promote(CATEGORY, "FIRST")
    assert open_proposals(CATEGORY) == []  # SECOND was only compared with the old champion.
    promote(CATEGORY, old)  # Rollback: FIRST must not come back by itself.
    assert [item["new_champion"] for item in open_proposals(CATEGORY)] == ["SECOND"]


def test_one_message_in_ten_goes_to_the_candidate(monkeypatch):
    old = champion_id(CATEGORY)
    rolls = iter([0.05, 0.05, 0.15])
    monkeypatch.setattr(serve.random, "random", lambda: next(rolls))
    assert serve.active_prompt_id(CATEGORY) == old  # No test is running.
    propose("CANDIDATE")
    assert serve.active_prompt_id(CATEGORY) == "CANDIDATE"
    assert serve.active_prompt_id(CATEGORY) == old


def test_a_promotion_from_the_command_line_reaches_the_running_server(monkeypatch):
    monkeypatch.setattr(serve.random, "random", lambda: 0.5)
    serve.active_prompt_id(CATEGORY)
    propose("CANDIDATE")
    promote(CATEGORY, "CANDIDATE")
    assert serve.active_prompt_id(CATEGORY) == "CANDIDATE"


@pytest.mark.parametrize("weak,passed", [((), True), (("CANDIDATE",), False), (("CHAMPION",), True)])
def test_the_vault_check_looks_for_a_regression(weak, passed):
    old = champion_id(CATEGORY)
    propose("CANDIDATE")
    empty = asyncio.run(vault_check(Model(), CATEGORY, old, "CANDIDATE"))
    assert not empty.promote and "no vault cases" in empty.note
    add_vault_cases()
    assert asyncio.run(vault_check(Model(weak), CATEGORY, old, "CANDIDATE")).promote is passed
