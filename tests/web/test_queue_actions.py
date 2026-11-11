import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web.app import create_app


@pytest.fixture
def env(tmp_path):
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    conn = dbmod.connect(tmp_path / "t.db")
    return TestClient(app), conn


def _queued(conn, status="queued"):
    jid, _ = dbmod.upsert_job(conn, dedupe_key=f"k{status}", title="Head of AI",
                              company="Acme", location="London", source="adzuna",
                              apply_url="https://x/1", description="d")
    return dbmod.create_application(conn, jid, status)


def test_approve_sets_status(env):
    client, conn = env
    app_id = _queued(conn)
    r = client.post(f"/api/applications/{app_id}/action", json={"action": "approve"})
    assert r.status_code == 200 and r.json()["status"] == "approved"
    assert dbmod.get_application(conn, app_id)["status"] == "approved"


def test_reject_records_preference(env):
    client, conn = env
    app_id = _queued(conn)
    r = client.post(f"/api/applications/{app_id}/action",
                    json={"action": "reject", "reason": "agency posting, not direct"})
    assert r.json()["status"] == "rejected_by_me"
    prefs = dbmod.list_preferences(conn)
    assert len(prefs) == 1 and "agency posting" in prefs[0] and "Acme" in prefs[0]


def test_reject_without_reason_records_no_preference(env):
    client, conn = env
    app_id = _queued(conn)
    client.post(f"/api/applications/{app_id}/action", json={"action": "reject"})
    assert dbmod.list_preferences(conn) == []


def test_manual_action(env):
    client, conn = env
    app_id = _queued(conn)
    assert client.post(f"/api/applications/{app_id}/action",
                       json={"action": "manual"}).json()["status"] == "needs_manual"


def test_unknown_action_and_missing_application(env):
    client, conn = env
    app_id = _queued(conn)
    assert client.post(f"/api/applications/{app_id}/action",
                       json={"action": "launch"}).status_code == 400
    assert client.post("/api/applications/999/action",
                       json={"action": "approve"}).status_code == 404


def test_approve_rejects_bad_source_status(env):
    client, conn = env
    app_id = _queued(conn, status="generating")
    assert client.post(f"/api/applications/{app_id}/action",
                       json={"action": "approve"}).status_code == 400


def test_patch_updates_letter_notes_status(env):
    client, conn = env
    app_id = _queued(conn)
    r = client.patch(f"/api/applications/{app_id}",
                     json={"cover_letter": "Dear Acme, revised.", "notes": "referred by Ana",
                           "status": "interviewing"})
    assert r.status_code == 204
    row = dbmod.get_application(conn, app_id)
    assert row["cover_letter"].endswith("revised.") and row["notes"] == "referred by Ana"
    assert row["status"] == "interviewing"


def test_patch_rejects_unknown_status(env):
    client, conn = env
    app_id = _queued(conn)
    assert client.patch(f"/api/applications/{app_id}", json={"status": "submitted"}).status_code == 400


def test_queue_status_filter(env):
    client, conn = env
    _queued(conn, status="queued")
    _queued(conn, status="critics_unresolved")
    assert len(client.get("/api/queue").json()) == 1
    assert len(client.get("/api/queue?status=critics_unresolved").json()) == 1


@pytest.mark.parametrize("start", ["queued", "ready", "critics_unresolved",
                                   "approved", "needs_manual"])
def test_he_can_say_he_sent_it_from_anywhere_a_pack_can_sit(env, start):
    # He applies to these by hand, so "I have sent this" is a statement about the outside
    # world, not a step in a workflow. It has to be available after an approve and after
    # a spell in needs_manual, which is where the four he had already applied for sat.
    client, conn = env
    app_id = _queued(conn, start)
    r = client.post(f"/api/applications/{app_id}/action", json={"action": "applied"})
    assert r.status_code == 200 and r.json()["status"] == "applied"
    assert dbmod.get_application(conn, app_id)["status"] == "applied"


def test_a_sent_application_leaves_the_queue_for_the_tracker(env):
    # The bug behind the confusion: needs_manual was the one status listed in BOTH, so a
    # job he had already applied for kept showing up as work still waiting on him.
    from jobagent.web.app import TRACKER_STATUSES

    client, conn = env
    app_id = _queued(conn)
    client.post(f"/api/applications/{app_id}/action", json={"action": "applied"})

    assert "applied" in TRACKER_STATUSES
    assert client.get("/api/queue?status=applied").json()[0]["id"] == app_id
    for open_list in ("queued", "ready", "critics_unresolved"):
        assert client.get(f"/api/queue?status={open_list}").json() == []


def test_marking_applied_from_a_pack_still_being_built_is_refused(env):
    client, conn = env
    app_id = _queued(conn, "generating")
    r = client.post(f"/api/applications/{app_id}/action", json={"action": "applied"})
    assert r.status_code == 400 and "generating" in r.json()["detail"]


def test_a_tracked_application_can_still_fetch_its_pdf(env, tmp_path):
    # The tracker links /api/packs/<id>/cv.pdf for rows that have left the queue. The
    # endpoint must keep serving them: an applied row is exactly when he wants the file,
    # because that is the one he uploads to a portal by hand.
    client, conn = env
    app_id = _queued(conn)
    pdf = tmp_path / "cv.pdf"
    pdf.write_bytes(b"%PDF-1.4 fake")
    dbmod.update_application(conn, app_id, pdf_path=str(pdf), cv_path=str(pdf))
    client.post(f"/api/applications/{app_id}/action", json={"action": "applied"})

    assert client.get(f"/api/queue?status=applied").json()[0]["pdf_path"] == str(pdf)
    r = client.get(f"/api/packs/{app_id}/cv.pdf")
    assert r.status_code == 200 and r.content == b"%PDF-1.4 fake"
