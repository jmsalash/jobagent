import json
import pytest
from jobagent import db


@pytest.fixture
def conn(tmp_path):
    return db.connect(tmp_path / "t.db")


def _pack(conn, key, company, notes):
    jid, _ = db.upsert_job(conn, dedupe_key=key, title="Head of AI", company=company,
                           location="London", source="adzuna", apply_url="u", description="d")
    app_id = db.create_application(conn, jid, "critics_unresolved")
    db.update_application(conn, app_id, critiques_json=json.dumps(
        [{"critic": "recruiter", "passed": False, "notes": notes}]))
    return app_id


def test_critic_notes_flattens_stored_critiques(conn):
    _pack(conn, "k1", "Acme", ["top third is BI heavy", "letter is generic"])
    rows = db.critic_notes(conn)
    assert len(rows) == 2
    assert {r["note"] for r in rows} == {"top third is BI heavy", "letter is generic"}
    assert rows[0]["company"] == "Acme" and rows[0]["critic"] == "recruiter"


def test_critic_notes_handles_packs_without_critiques(conn):
    jid, _ = db.upsert_job(conn, dedupe_key="k2", title="t", company="c", location="l",
                           source="s", apply_url="u", description="d")
    db.create_application(conn, jid, "generating")
    assert db.critic_notes(conn) == []


def _raw_pack(conn, key, company, raw_critiques_json):
    jid, _ = db.upsert_job(conn, dedupe_key=key, title="t", company=company, location="l",
                           source="s", apply_url="u", description="d")
    app_id = db.create_application(conn, jid, "critics_unresolved")
    db.update_application(conn, app_id, critiques_json=raw_critiques_json)
    return app_id


def test_critic_notes_skips_malformed_rows_but_keeps_valid_ones(conn):
    # a good row, whose notes must survive the presence of bad rows elsewhere
    _pack(conn, "k1", "Acme", ["top third is BI heavy"])
    # critiques_json is a JSON object, not a list of critiques
    _raw_pack(conn, "k2", "Bad1", json.dumps({"critic": "recruiter"}))
    # critiques_json is a list whose items are not critique dicts
    _raw_pack(conn, "k3", "Bad2", json.dumps(["not-a-dict"]))
    # a critique whose notes list mixes a string with non-string items
    _raw_pack(conn, "k4", "Bad3", json.dumps(
        [{"critic": "recruiter", "passed": False, "notes": ["ok note", {"nested": "dict"}, 42]}]))

    rows = db.critic_notes(conn)
    notes = {r["note"] for r in rows}
    assert "top third is BI heavy" in notes
    assert "ok note" in notes
    # non-string notes must be skipped outright, never str()-ed into a repr
    assert not any("nested" in n for n in notes)
    assert "42" not in notes
