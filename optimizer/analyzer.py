from __future__ import annotations

import json
from collections import defaultdict

from .db import conn, new_id
from .models import FailureTheme

MIN_FAILURES_FOR_THEME = 2  # A single failure isn't a pattern.


def analyze_failures(category: str, champion_id: str, run_id: str) -> list[FailureTheme]:
    """Which metrics the champion fails most, from train rows only. Holdout and vault data are
    structurally unreachable here."""
    with conn() as connection:
        rows = connection.execute("""SELECT e.case_id,e.metrics FROM eval_results e
            JOIN benchmark_cases b ON b.case_id=e.case_id WHERE e.run_id=? AND e.prompt_id=?
            AND b.category=? AND b.split='train'""", (run_id, champion_id, category)).fetchall()

    buckets: dict[str, list[str]] = defaultdict(list)
    for row in rows:
        for item in json.loads(row["metrics"]):
            if not item["passed"]:
                buckets[item["name"]].append(row["case_id"])

    significant = {label: ids for label, ids in buckets.items() if len(ids) >= MIN_FAILURES_FOR_THEME}
    return [
        FailureTheme(theme_id=new_id("theme"), category=category, label=label, exemplar_case_ids=case_ids[:5])
        for label, case_ids in sorted(significant.items(), key=lambda item: -len(item[1]))[:4]
    ]
