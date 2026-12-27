"""What a score measures, for both kinds of prompt."""
import json

import pytest

from optimizer.evaluators import (
    PROMPT_PARTS, format_valid, no_direct_answer, prompt_length, prompt_parts, prompt_structure, schema_match,
)
from optimizer.models import BenchmarkCase
from optimizer.runner import user_input

RECORD = {"name": "Asha", "email": "asha@example.com"}
EXTRACTION = BenchmarkCase(
    case_id="e", category="extraction", input={"text": "Asha, asha@example.com", "fields": list(RECORD)},
    expected={"json": RECORD}, difficulty="hard", split="train",
)
IDEA = BenchmarkCase(case_id="p", category="prompt_design", input={"text": "a script that renames files"}, expected={}, difficulty="hard", split="train")
FULL_PROMPT = "\n\n".join(f"# {part.capitalize()}\nSome details that say what is wanted here." for part in PROMPT_PARTS)


@pytest.mark.parametrize("answer,score", [
    (RECORD, 1.0),
    ({"name": "Asha"}, 0.5),
    ({**RECORD, "phone": "invented"}, pytest.approx(2 / 3)),
    ({}, 0.0),
])
def test_missing_and_invented_keys_both_cost_points(answer, score):
    assert schema_match(EXTRACTION, json.dumps(answer)).score == score


@pytest.mark.parametrize("answer,valid", [
    (json.dumps(RECORD), True),
    (f"```json\n{json.dumps(RECORD)}\n```", True),
    (f"Sure, here it is: {json.dumps(RECORD)}", False),
    (f"{json.dumps(RECORD)} I hope this helps", False),
])
def test_the_format_is_the_json_alone(answer, valid):
    assert format_valid(EXTRACTION, answer).passed is valid


def test_a_complete_prompt_gets_full_marks():
    answer = f"## Copy-ready prompt\n\n```\n{FULL_PROMPT}\n```\n\nNotes\n- none"
    assert prompt_structure(IDEA, answer).score == 1.0
    assert prompt_length(IDEA, answer).passed
    assert no_direct_answer(IDEA, answer).passed


def test_a_thin_prompt_scores_lower_than_a_complete_one():
    answer = "Copy-ready prompt\n\n```\nYou are an expert. Write a script that renames files.\n```"
    result = prompt_structure(IDEA, answer)
    assert result.score == pytest.approx(0.25 + 0.25 + 0.5 * 0.5 / 8)
    assert not result.passed
    assert not prompt_length(IDEA, answer).passed


def test_code_written_for_the_user_is_a_direct_answer():
    answer = "Here you go:\n\n```python\nimport os\nfor name in os.listdir('.'):\n    os.rename(name, name.lower())\n```"
    assert not no_direct_answer(IDEA, answer).passed


def test_one_heading_stands_for_one_part():
    parts = prompt_parts("# Requirements and constraints\nUse Python.")
    assert parts["requirements"] == 1.0
    assert parts["constraints"] == 0.5
    assert parts["role"] == 0.0


def test_a_test_case_reads_like_a_real_message():
    assert user_input(IDEA) == "a script that renames files"  # What POST /query sends for the same idea.
    assert json.loads(user_input(EXTRACTION)) == EXTRACTION.input
