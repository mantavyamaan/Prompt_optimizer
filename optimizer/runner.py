from __future__ import annotations

import asyncio
import functools
import hashlib
import json
import time
from pathlib import Path

from .backends import ModelUnavailable
from .compiler import code_sha, compile_prompt
from .db import conn, dumps, new_id
from .evaluators import EVALUATORS
from .models import BenchmarkCase, GenParams, Prompt, PromptModules, RunManifest

CONCURRENCY = 4


@functools.lru_cache(maxsize=1)
def scoring_sha() -> str:
    """Changes whenever the code that renders or scores a case does, so old scores aren't reused."""
    folder = Path(__file__).parent
    sources = (folder / name for name in ("compiler.py", "evaluators.py", "runner.py"))
    return hashlib.sha256(b"\0".join(source.read_bytes() for source in sources)).hexdigest()[:8]


def dataset_snapshot_id(category: str, split: str) -> str:
    with conn() as connection:
        rows = connection.execute(
            "SELECT case_id FROM benchmark_cases WHERE category=? AND split=? ORDER BY case_id",
            (category, split),
        ).fetchall()
    return hashlib.sha256(",".join(row["case_id"] for row in rows).encode()).hexdigest()[:16]


def open_manifest(model_tag: str, category: str, split: str) -> RunManifest:
    compiler_sha = code_sha()
    manifest = RunManifest(
        run_id=new_id("run"), model_tag=model_tag,
        dataset_snapshot_id=dataset_snapshot_id(category, split),
        compiler_sha=compiler_sha,
        evaluator_sha=scoring_sha(),
    )
    with conn() as connection:
        connection.execute(
            """INSERT INTO run_manifests
            (run_id,model_tag,judge_tag,rubric_version,dataset_snapshot_id,compiler_sha,evaluator_sha,split,category)
            VALUES (?,?,?,?,?,?,?,?,?)""",
            (
                manifest.run_id, manifest.model_tag, manifest.judge_tag,
                manifest.rubric_version, manifest.dataset_snapshot_id,
                manifest.compiler_sha, manifest.evaluator_sha, split, category,
            ),
        )
    return manifest


def load_cases(category: str, split: str) -> list[BenchmarkCase]:
    with conn() as connection:
        rows = connection.execute(
            "SELECT * FROM benchmark_cases WHERE category=? AND split=? ORDER BY difficulty,case_id",
            (category, split),
        ).fetchall()
    return [
        BenchmarkCase(
            case_id=row["case_id"], category=row["category"], input=json.loads(row["input"]),
            expected=json.loads(row["expected"]) if row["expected"] else None,
            difficulty=row["difficulty"], split=row["split"], source=row["source"],
            label_confidence=row["label_confidence"],
        )
        for row in rows
    ]


def load_prompt(prompt_id: str) -> Prompt:
    with conn() as connection:
        row = connection.execute("SELECT * FROM prompts WHERE prompt_id=?", (prompt_id,)).fetchone()
    if row is None:
        raise KeyError(f"prompt not found: {prompt_id}")
    return Prompt(
        prompt_id=row["prompt_id"], category=row["category"],
        modules=PromptModules.model_validate_json(row["modules"]),
        gen_params=GenParams.model_validate_json(row["gen_params"]),
        parent_id=row["parent_id"], lineage_depth=row["lineage_depth"],
        mutation_note=row["mutation_note"], compiled_hash=row["compiled_hash"],
        status=row["status"],
    )


def user_input(case: BenchmarkCase) -> str:
    """What the model gets to read: an idea as the user typed it, or an extraction request as JSON."""
    if case.category == "prompt_design" and case.input.get("text"):
        return str(case.input["text"])
    return json.dumps(case.input, sort_keys=True)


async def run_benchmark(backend, run_id: str, prompt: Prompt, cases: list[BenchmarkCase]) -> None:
    """Run missing case records only; the composite primary key makes reruns safe.

    An answer that is wrong, too slow or refused is saved and scores 0. When the model service
    itself fails, nothing is saved for that case and ModelUnavailable is raised at the end,
    because a broken connection must not count against a prompt.
    """
    with conn() as connection:
        done = {
            row["case_id"]
            for row in connection.execute(
                "SELECT case_id FROM eval_results WHERE run_id=? AND prompt_id=?",
                (run_id, prompt.prompt_id),
            )
        }

    limiter = asyncio.Semaphore(CONCURRENCY)
    unanswered: list[ModelUnavailable] = []

    async def evaluate(case: BenchmarkCase) -> None:
        async with limiter:
            if unanswered:
                return  # The service is down: don't wait for every other case to fail as well.
            rendered = compile_prompt(prompt.modules, {"user_input": user_input(case)})
            timing: dict[str, int] = {}
            start = time.perf_counter()
            try:
                output = await backend.generate(
                    rendered, case.input, case.expected, prompt.gen_params, timing=timing,
                )
            except ModelUnavailable as exc:
                unanswered.append(exc)
                return
            except Exception as exc:
                output = f"ERROR: {type(exc).__name__}: {exc}"
            latency_ms = timing.get("ms", int((time.perf_counter() - start) * 1000))
            metrics = [metric(case, output).model_dump() for metric in EVALUATORS.get(case.category, ())]
            with conn() as connection:
                connection.execute(
                    "INSERT OR IGNORE INTO eval_results VALUES (?,?,?,?,?,?)",
                    (run_id, prompt.prompt_id, case.case_id, output, dumps(metrics), latency_ms),
                )

    await asyncio.gather(*(evaluate(case) for case in cases if case.case_id not in done))
    with conn() as connection:
        # A run is complete when it holds every case of its split, not after its first batch.
        connection.execute(
            """UPDATE run_manifests SET completed=(
                (SELECT COUNT(*) FROM eval_results e WHERE e.run_id=run_manifests.run_id AND e.prompt_id=?) >=
                (SELECT COUNT(*) FROM benchmark_cases b WHERE b.category=run_manifests.category AND b.split=run_manifests.split)
            ) WHERE run_id=?""",
            (prompt.prompt_id, run_id),
        )
    if unanswered:
        raise ModelUnavailable(f"The model service stopped answering, so nothing was judged ({unanswered[0]})")


def per_case_scores(run_id: str, prompt_id: str) -> dict[str, float]:
    with conn() as connection:
        rows = connection.execute(
            "SELECT case_id,metrics FROM eval_results WHERE run_id=? AND prompt_id=?",
            (run_id, prompt_id),
        ).fetchall()
    result: dict[str, float] = {}
    for row in rows:
        primary = next(
            (metric["score"] for metric in json.loads(row["metrics"]) if metric["name"].startswith("primary:")),
            None,
        )
        if primary is not None:
            result[row["case_id"]] = float(primary)
    return result


def find_completed_run(prompt_id: str, model_tag: str, category: str, split: str) -> str | None:
    """A full earlier run of this prompt with the same model, cases and scoring code."""
    snapshot = dataset_snapshot_id(category, split)
    with conn() as connection:
        row = connection.execute(
            """SELECT r.run_id FROM run_manifests r JOIN eval_results e ON e.run_id=r.run_id
            WHERE e.prompt_id=? AND r.model_tag=? AND r.category=? AND r.split=? AND r.dataset_snapshot_id=?
            AND r.evaluator_sha=? AND r.completed=1 GROUP BY r.run_id HAVING COUNT(*)=(SELECT COUNT(*) FROM benchmark_cases WHERE category=? AND split=?)
            ORDER BY r.started_at DESC LIMIT 1""",
            (prompt_id, model_tag, category, split, snapshot, scoring_sha(), category, split),
        ).fetchone()
    return row["run_id"] if row else None
