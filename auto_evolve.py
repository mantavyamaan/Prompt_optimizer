import asyncio

from optimizer.cycle import champion_id, close_proposal, nightly_cycle, open_proposals, promote, vault_check
from optimizer.db import conn
from optimizer.serve import build_backend
from optimizer.synthetic import _run_generation, add_low_rated_ideas

# Categories that the evolution loop targets.
EVOLVE_CATEGORIES = ["extraction", "prompt_design"]
SYNTHETIC_DATA_THRESHOLD = 150  # Generate more data when below this count.
SYNTHETIC_BATCH_SIZE = 5
CYCLE_SLEEP_SECONDS = 300  # 5 minutes between cycles.

# The A/B test on real ratings.
MIN_RATINGS = 5  # For the champion and for the candidate.
MAX_RATINGS = 20  # A candidate that hasn't won by then has lost.
REQUIRED_AVERAGE = 85


def ratings_since(prompt_id: str, since: str) -> list[int]:
    """The 0-100 ratings of a prompt's answers. A new rating of the same answer replaces the old one."""
    with conn() as connection:
        rows = connection.execute(
            """SELECT trace_id, signal FROM feedback WHERE prompt_id=? AND signal LIKE 'score:%' AND created_at>=?
            ORDER BY created_at, rowid""",
            (prompt_id, since),
        ).fetchall()
    latest: dict[str, int] = {}
    for row in rows:
        score = row["signal"].removeprefix("score:")
        if score.isdigit() and int(score) <= 100:
            latest[row["trace_id"]] = int(score)
    return list(latest.values())


async def check_ab_test(category: str, backend) -> None:
    """Decide the running A/B test from the ratings that both prompts got since it began.

    The candidate wins with an average of at least 85 that is also no lower than the champion's.
    Before it takes over, it must pass the vault check as well.
    """
    proposals = open_proposals(category)
    if not proposals:
        return
    test = proposals[0]
    candidate, champion = test["new_champion"], test["old_champion"]
    new, old = ratings_since(candidate, test["created_at"]), ratings_since(champion, test["created_at"])
    if len(new) < MIN_RATINGS or len(old) < MIN_RATINGS:
        return
    new_average, old_average = sum(new) / len(new), sum(old) / len(old)
    result = f"{new_average:.1f} from {len(new)} ratings, against {old_average:.1f} from {len(old)} for the champion"
    if new_average >= max(REQUIRED_AVERAGE, old_average):
        verdict = await vault_check(backend, category, champion, candidate)
        if verdict.promote and champion_id(category) == champion:
            promote(category, candidate)
            print(f"[{category}] A/B test won: {candidate} got {result}. It is the champion now.")
        else:
            print(f"[{category}] {candidate} got {result}, but isn't promoted: {verdict.note}.")
    elif len(new) >= MAX_RATINGS:
        close_proposal(category, candidate, confirmed=False)
        print(f"[{category}] A/B test lost: {candidate} got {result}.")


async def evolve(category: str, backend) -> None:
    """One round for one category: add test data, decide the A/B test, try new variants."""
    added = add_low_rated_ideas(category)
    if added:
        print(f"[{category}] Added {added} low-rated idea(s) to the train cases.")
    with conn() as connection:
        case_count = connection.execute(
            "SELECT COUNT(*) as c FROM benchmark_cases WHERE category=?", (category,)
        ).fetchone()["c"]
    if case_count < SYNTHETIC_DATA_THRESHOLD:
        print(f"[{category}] Dataset has {case_count} cases. Generating {SYNTHETIC_BATCH_SIZE} more...")
        await _run_generation(category, SYNTHETIC_BATCH_SIZE, backend)

    await check_ab_test(category, backend)

    print(f"Running optimization cycle for '{category}'...")
    verdict = await nightly_cycle(backend, category)
    if verdict is None:
        print(f"[{category}] No champion or training data found. Skipping.")
        return
    print(f"[{category}] Cycle completed. Verdict: promote={verdict.promote}, note='{verdict.note}'")
    if verdict.promote:
        print(f"[{category}] Candidate {verdict.challenger_id} is eligible for review and the A/B test.")


async def run_loop(backend=None) -> None:
    """Continuous evolution loop. Accepts a shared backend to avoid duplicate clients."""
    print("Starting continuous evolution loop...")
    if backend is None:
        backend = build_backend()

    while True:
        # A failure in one category must not keep the others from evolving.
        for category in EVOLVE_CATEGORIES:
            try:
                await evolve(category, backend)
            except Exception as e:
                print(f"[{category}] Error during evolution cycle: {type(e).__name__}: {e}")

        print(f"Sleeping for {CYCLE_SLEEP_SECONDS // 60} minutes before next cycle...")
        await asyncio.sleep(CYCLE_SLEEP_SECONDS)


if __name__ == "__main__":
    asyncio.run(run_loop())
