import pytest
from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def test_list_all_jobs_sorts_on_a_known_column_only(conn):
    for t in ["beta", "Alpha", "gamma"]:
        db.create_job(conn, title=t, company="C", location="", source="t",
                      apply_url=f"https://x/{t}", description="")
    rows, total = db.list_all_jobs(conn, sort="title", direction="asc")
    assert [r["title"] for r in rows] == ["Alpha", "beta", "gamma"] and total == 3
    rows, _ = db.list_all_jobs(conn, sort="title", direction="desc")
    assert [r["title"] for r in rows] == ["gamma", "beta", "Alpha"]
    for key in ["rank", "company", "where", "fit", "screening", "stage", "found"]:
        assert len(db.list_all_jobs(conn, sort=key)[0]) == 3
    # Anything else falls back to the rank order and never reaches the SQL.
    rows, _ = db.list_all_jobs(conn, sort="title; DROP TABLE jobs", direction="asc")
    assert len(rows) == 3
