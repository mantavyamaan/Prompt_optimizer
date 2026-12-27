from __future__ import annotations

import json
import re

from .models import BenchmarkCase, MetricResult


def extract_json(text: str) -> str:
    text = text.strip()
    # Strip markdown code fences (anywhere in the string, not just start/end).
    text = re.sub(r"```(?:json)?\s*", "", text, flags=re.I)
    text = text.strip()
    decoder = json.JSONDecoder()
    start = text.find("{")
    if start < 0:
        raise ValueError("no JSON object found")
    value, end = decoder.raw_decode(text[start:])
    if not isinstance(value, dict):
        raise ValueError("JSON value is not an object")
    # Allow trailing whitespace and minor non-JSON characters (newlines, punctuation).
    tail = text[start + end:].strip()
    if tail and not re.fullmatch(r"[.,;:!?\s]*", tail):
        raise ValueError(f"unexpected content after JSON object: {tail[:40]!r}")
    return json.dumps(value, sort_keys=True)


def schema_match(case: BenchmarkCase, output: str) -> MetricResult:
    expected = (case.expected or {}).get("json")
    if expected is None:
        return MetricResult(name="primary:schema_match", passed=False, score=0, detail="no expected JSON")
    try:
        actual = json.loads(extract_json(output))
    except (ValueError, json.JSONDecodeError) as exc:
        return MetricResult(name="primary:schema_match", passed=False, score=0, detail=f"unparseable: {exc}")
    # An invented key is as wrong as a missing one, so both lower the score.
    keys = set(expected) | set(actual)
    matched = sum(key in actual and key in expected and actual[key] == expected[key] for key in keys)
    score = matched / len(keys) if keys else 1.0
    return MetricResult(name="primary:schema_match", passed=score == 1, score=score, detail=f"{matched}/{len(keys)} keys")


def format_valid(case: BenchmarkCase, output: str) -> MetricResult:
    """The answer must be the JSON object alone; schema_match also reads one after an introduction."""
    try:
        extract_json(output)
    except ValueError as exc:
        return MetricResult(name="format_valid", passed=False, score=0, detail=str(exc))
    if not re.match(r"(?:```(?:json)?\s*)?\{", output.strip(), re.I):
        return MetricResult(name="format_valid", passed=False, score=0, detail="text before the JSON object")
    return MetricResult(name="format_valid", passed=True, score=1)


def length_ratio(case: BenchmarkCase, output: str) -> MetricResult:
    cap = float((case.expected or {}).get("max_length_ratio", 20))
    ratio = len(output) / max(1, len(json.dumps(case.input)))
    passed = ratio <= cap
    return MetricResult(name="length_ratio", passed=passed, score=1 if passed else 0, detail=f"ratio={ratio:.2f}, cap={cap:.2f}")


# ── prompt_design evaluators ───────────────────────────────────────────────────

# The eight parts that the Prompt Architect promises, and the words that give each one away.
PROMPT_PARTS = {
    "role": r"\b(expert role|role|persona|you are|act as)\b",
    "objective": r"\b(objectives?|goals?|mission|purpose|task)\b",
    "context": r"\b(context|background|audience|assumptions?|situation)\b",
    "requirements": r"\b(requirements?|must|features?|needs to|should)\b",
    "constraints": r"\b(constraints?|do not|don't|avoid|never|limitations?|boundaries)\b",
    "deliverables": r"\b(deliverables?|deliver|provide|produce|include)\b",
    "quality bar": r"\b(quality|verify|verification|acceptance|success criteria|checklist|standards?)\b",
    "output format": r"\b(output|format|response structure|structure your|respond|return)\b",
}
_HEADING_LINE = re.compile(r"^\s*(#{1,6}\s|\*\*|\d+[.)]\s*\*\*|<\w)")
_COPY_READY = re.compile(r"copy.?ready\s+prompt", re.I)


def _has_heading(output: str) -> bool:
    return bool(_COPY_READY.search(output))


def prompt_block(output: str) -> str | None:
    """The prompt itself: from the first code fence that opens a line to the last one."""
    fences = list(re.finditer(r"^[ \t]*```.*$", output, re.M))
    if len(fences) < 2:
        return None
    return output[fences[0].end():fences[-1].start()].strip() or None


def prompt_parts(prompt: str) -> dict[str, float]:
    """1 for a part with its own heading, 0.5 for one that is only mentioned, 0 for a missing one."""
    lines = prompt.split("\n")
    headings = {
        index for index, line in enumerate(lines)
        if _HEADING_LINE.match(line) or (len(line) < 60 and line.rstrip().endswith(":"))
    }
    scores: dict[str, float] = {}
    for part, words in PROMPT_PARTS.items():
        own = next((index for index in sorted(headings) if re.search(words, lines[index], re.I)), None)
        if own is not None:
            headings.discard(own)  # One heading can't stand for two parts.
            scores[part] = 1.0
        else:
            scores[part] = 0.5 if re.search(words, prompt, re.I) else 0.0
    return scores


def prompt_structure(case: BenchmarkCase, output: str) -> MetricResult:
    """Primary metric: the copy-ready heading (1/4), a code block (1/4) and the eight parts in it (1/2)."""
    heading, block = _has_heading(output), prompt_block(output)
    parts = prompt_parts(block or "")
    score = (0.25 if heading else 0.0) + (0.25 if block else 0.0) + 0.5 * sum(parts.values()) / len(parts)
    missing = [part for part, value in parts.items() if value == 0]
    detail = f"heading={'yes' if heading else 'no'}, code_block={'yes' if block else 'no'}, missing={', '.join(missing) or 'none'}"
    return MetricResult(name="primary:prompt_structure", passed=heading and bool(block) and not missing, score=score, detail=detail)


def prompt_length(case: BenchmarkCase, output: str) -> MetricResult:
    """The prompt itself, without the notes around it, must have 200 to 6000 characters."""
    n = len(prompt_block(output) or "")
    passed = 200 <= n <= 6000
    return MetricResult(name="prompt_length", passed=passed, score=1.0 if passed else 0.0, detail=f"length={n}")


def no_direct_answer(case: BenchmarkCase, output: str) -> MetricResult:
    """The optimizer must return a prompt, not do the user's task.

    Only the heading tells them apart: a direct answer to "write a script" has a code block too.
    """
    passed = _has_heading(output)
    return MetricResult(name="no_direct_answer", passed=passed, score=1.0 if passed else 0.0,
                        detail="copy-ready heading present" if passed else "looks like direct answer")


EVALUATORS: dict[str, tuple] = {
    "extraction": (schema_match, format_valid, length_ratio),
    "prompt_design": (prompt_structure, prompt_length, no_direct_answer),
}
