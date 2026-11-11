import json
import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web.app import create_app


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    return TestClient(app), dbmod.connect(tmp_path / "t.db")


def _pack(conn, key, company, notes):
    jid, _ = dbmod.upsert_job(conn, dedupe_key=key, title="Head of AI", company=company,
                              location="London", source="adzuna", apply_url="u", description="d")
    app_id = dbmod.create_application(conn, jid, "critics_unresolved")
    dbmod.update_application(conn, app_id, critiques_json=json.dumps(
        [{"critic": "recruiter", "passed": False, "notes": notes}]))
    return app_id


def test_insights_empty_when_nothing_recurs(env):
    client, conn = env
    _pack(conn, "k1", "Acme", ["the top third is BI heavy"])
    assert client.get("/api/insights").json()["patterns"] == []


def test_insights_reports_a_recurring_pattern(env):
    client, conn = env
    _pack(conn, "k1", "Acme", ["the top third is BI heavy"])
    _pack(conn, "k2", "Globex", ["a recruiter scanning the top third sees Power BI"])
    patterns = client.get("/api/insights").json()["patterns"]
    assert len(patterns) == 1 and patterns[0]["count"] == 2
    assert len(patterns[0]["examples"]) == 2
