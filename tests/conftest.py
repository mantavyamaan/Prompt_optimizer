import pytest

from optimizer import db
from optimizer.seed import seed_all


@pytest.fixture(autouse=True)
def own_database(tmp_path, monkeypatch):
    """Every test gets a fresh, seeded database, so tests never touch your own optimizer.db."""
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "optimizer.db")
    seed_all()


@pytest.fixture
def champion_of():
    def find(category: str) -> str:
        with db.conn() as connection:
            return connection.execute(
                "SELECT prompt_id FROM prompts WHERE category=? AND status='champion'", (category,)
            ).fetchone()["prompt_id"]
    return find
