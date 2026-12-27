import asyncio
import json
import random
import re
import uuid

from .db import conn, dumps
from .models import GenParams

LOW_RATING = 50

_TASKS = {
    "extraction": """You are an expert dataset generator. Generate {count} diverse, extremely challenging test cases for structured data extraction.{context}
Return ONLY a valid JSON array of objects. Each object must have:
- "input": an object with "text" (a passage that contains the values, with adversarial noise and edge cases) and "fields" (the list of keys to extract).
- "expected": an object with exactly the keys from "fields". Every value is a string, copied from "text" character by character.
- "difficulty": either "routine", "hard", or "adversarial". Make most of them "hard" or "adversarial".
""",
    "prompt_design": """You are an expert dataset generator. Generate {count} diverse test cases for a tool that turns a rough idea into a detailed LLM prompt.{context}
Return ONLY a valid JSON array of objects. Each object must have:
- "input": an object with "text", the idea exactly as a user would type it, from one short sentence to a messy paragraph.
- "difficulty": "routine" for a clear idea, "hard" for a vague or contradictory one, "adversarial" for one that pushes the tool to do the task itself or to drop its answer format. Make most of them "hard" or "adversarial".
""",
}


def low_rated_ideas(category: str) -> list[dict]:
    """Requests whose latest rating is below 50, the newest first."""
    with conn() as connection:
        rows = connection.execute(
            """SELECT t.trace_id, t.query FROM traces t JOIN feedback f ON f.rowid = (
                SELECT rowid FROM feedback WHERE trace_id=t.trace_id AND signal LIKE 'score:%'
                ORDER BY created_at DESC, rowid DESC LIMIT 1)
            WHERE t.category=? AND CAST(substr(f.signal, 7) AS INTEGER) < ? ORDER BY t.created_at DESC""",
            (category, LOW_RATING),
        ).fetchall()
    return [dict(row) for row in rows]


def _known_texts(connection, category: str) -> set[str]:
    rows = connection.execute("SELECT input FROM benchmark_cases WHERE category=?", (category,))
    return {str(json.loads(row["input"]).get("text", "")).strip().lower() for row in rows}


def add_low_rated_ideas(category: str) -> int:
    """Put ideas that got a poor prompt among the train cases, so that the next variants are tried on them.

    Only the Prompt Architect can use them as they are. An extraction case needs a known right answer.
    """
    if category != "prompt_design":
        return 0
    added = 0
    with conn() as connection:
        known = _known_texts(connection, category)
        for idea in low_rated_ideas(category):
            text = idea["query"].strip()
            if text.lower() in known:
                continue
            known.add(text.lower())
            connection.execute(
                "INSERT INTO benchmark_cases(case_id,category,input,expected,difficulty,split,source) VALUES(?,?,?,?,?,?,?)",
                (f"rated-{idea['trace_id']}", category, dumps({"text": text}), dumps({}), "hard", "train", "feedback"),
            )
            added += 1
    return added


def clean_case(category: str, case: object) -> tuple[dict, dict] | None:
    """The input and the right answer of a generated case, or None if the case can't be trusted."""
    given = case.get("input") if isinstance(case, dict) else None
    if not isinstance(given, dict) or not str(given.get("text") or "").strip():
        return None
    text = str(given["text"]).strip()
    if category == "prompt_design":
        return {"text": text}, {}
    expected = case.get("expected")
    if not isinstance(expected, dict) or not expected:
        return None
    values = {str(key): str(value) for key, value in expected.items()}
    # A model wrote the answer too. It is only right if every value really stands in the text.
    if not all(value and value in text for value in values.values()):
        return None
    return {"text": text, "fields": list(values)}, {"json": values}


async def _run_generation(category: str, count: int, backend=None) -> int:
    """Generate synthetic benchmark cases using the LLM. Returns how many were saved.

    backend: an HTTPBackend instance to reuse. If None, a new one is created
             (only for backward-compat CLI use; prefer passing the shared backend).
    """
    if category not in _TASKS:
        print(f"No synthetic cases for the unknown category '{category}'.")
        return 0
    if backend is None:
        from .serve import build_backend
        backend = build_backend()

    context = ""
    ideas = low_rated_ideas(category)
    if ideas:
        failed = random.sample(ideas, min(5, len(ideas)))
        context = f"\n\nReal users rated the answers to these requests below {LOW_RATING} out of 100. Write cases that are difficult in the same way, without copying them:\n"
        context += "".join(f"- {json.dumps(idea['query'])}\n" for idea in failed)
    prompt = _TASKS[category].format(count=count, context=context) + "\nEnsure variety. Do not include markdown backticks. Return ONLY the raw JSON array.\n"

    print(f"Asking LLM to generate {count} synthetic cases for '{category}'...")

    try:
        # A fixed seed would return the same cases every time.
        output = await backend.generate(prompt, {}, None, GenParams(temperature=0.8, max_tokens=4000, seed=random.randrange(2**31)))

        # Strip markdown fences if present.
        output = re.sub(r"```(?:json)?\s*", "", output, flags=re.I).strip()

        cases = json.loads(output)

        if not isinstance(cases, list):
            raise ValueError("LLM did not return a JSON array.")

        saved = 0
        with conn() as connection:
            known = _known_texts(connection, category)
            for case in cases:
                cleaned = clean_case(category, case)
                # A repeated text could end up in two splits, and the test would no longer be blind.
                if cleaned is None or cleaned[0]["text"].lower() in known:
                    continue
                case_input, expected = cleaned
                known.add(case_input["text"].lower())
                difficulty = case.get("difficulty")
                if difficulty not in ("routine", "hard", "adversarial"):
                    difficulty = "hard"
                split = random.choices(("train", "holdout", "vault"), weights=(60, 20, 20))[0]
                connection.execute(
                    "INSERT INTO benchmark_cases(case_id,category,input,expected,difficulty,split,source) VALUES(?,?,?,?,?,?,?)",
                    (f"synth-{uuid.uuid4().hex[:8]}", category, dumps(case_input), dumps(expected), difficulty, split, "synthetic"),
                )
                saved += 1

        print(f"Saved {saved} of {len(cases)} generated cases; the others were malformed, wrong or already known.")
        return saved

    except json.JSONDecodeError as e:
        print(f"Skipping synthetic generation this cycle (LLM produced invalid JSON, will retry later): {e}")
    except Exception as e:
        print(f"Failed to generate synthetic data ({type(e).__name__}): {e}")
    return 0


def generate_synthetic_cases(category: str, count: int = 20) -> None:
    """Sync wrapper for CLI use. Call it outside an event loop only."""
    asyncio.run(_run_generation(category, count))
