"""Generated test cases: only the ones that can be trusted, and never the same one twice."""
import asyncio
import json

from optimizer.db import conn, new_id
from optimizer.runner import load_cases
from optimizer.synthetic import _run_generation, add_low_rated_ideas, clean_case, low_rated_ideas


class Writer:
    model_tag = "writer"

    def __init__(self, cases):
        self.cases, self.prompts, self.seeds = cases, [], []

    async def generate(self, prompt, case_input, expected, gen_params, priority=0, timing=None):
        self.prompts.append(prompt)
        self.seeds.append(gen_params.seed)
        return "```json\n" + json.dumps(self.cases) + "\n```"


def saved(category):
    return [case for split in ("train", "holdout", "vault") for case in load_cases(category, split) if case.source == "synthetic"]


def ask(query, *scores, category="prompt_design"):
    trace = new_id("trace")
    with conn() as connection:
        connection.execute(
            """INSERT INTO traces(trace_id,query,category,confidence,prompt_id,compiled_hash,output,latency_ms,model_tag)
            VALUES(?,?,?,1,'p','h','o',1,'m')""", (trace, query, category),
        )
        for score in scores:
            connection.execute("INSERT INTO feedback(feedback_id,trace_id,prompt_id,signal) VALUES(?,?,'p',?)", (new_id("feedback"), trace, f"score:{score}"))


def test_a_right_answer_that_is_not_in_the_text_is_thrown_away():
    good = {"input": {"text": "Paid 40 EUR to Lumen."}, "expected": {"amount": 40, "vendor": "Lumen"}}
    assert clean_case("extraction", good) == (
        {"text": "Paid 40 EUR to Lumen.", "fields": ["amount", "vendor"]}, {"json": {"amount": "40", "vendor": "Lumen"}},
    )
    assert clean_case("extraction", {**good, "expected": {"vendor": "Lumen Ltd"}}) is None
    assert clean_case("extraction", {**good, "expected": {}}) is None
    assert clean_case("extraction", {"input": {}, "expected": {"a": "b"}}) is None
    assert clean_case("extraction", "text") is None


def test_ideas_for_the_architect_are_ideas_and_not_records():
    writer = Writer([{"input": {"text": "an app for my dog"}, "difficulty": "hard"}, {"input": {"text": "An app for my dog"}}])
    assert asyncio.run(_run_generation("prompt_design", 2, writer)) == 1
    assert "rough idea" in writer.prompts[0] and "extract" not in writer.prompts[0]
    assert [case.input for case in saved("prompt_design")] == [{"text": "an app for my dog"}]


def test_the_same_case_is_not_saved_twice_and_the_seed_changes():
    writer = Writer([{"input": {"text": "Paid 40 EUR to Lumen."}, "expected": {"vendor": "Lumen"}, "difficulty": "odd"}])
    assert [asyncio.run(_run_generation("extraction", 1, writer)) for _ in range(3)] == [1, 0, 0]
    assert len(set(writer.seeds)) == 3
    assert saved("extraction")[0].difficulty == "hard"


def test_low_rated_ideas_become_train_cases_once():
    for number in range(40):
        ask(f"fine {number}", 90)
    ask("a poor one", 20)
    ask("rated again and better", 20, 80)
    assert [idea["query"] for idea in low_rated_ideas("prompt_design")] == ["a poor one"]
    assert (add_low_rated_ideas("prompt_design"), add_low_rated_ideas("prompt_design")) == (1, 0)
    assert [case.input["text"] for case in load_cases("prompt_design", "train")] == ["a poor one"]
    assert add_low_rated_ideas("extraction") == 0
