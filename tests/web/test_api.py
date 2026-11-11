import asyncio

import pytest
from fastapi.testclient import TestClient
from jobagent import db as dbmod
from jobagent.web.app import create_app


@pytest.fixture
def client(tmp_path, monkeypatch):
    async def fake_run(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        dbmod.update_application(conn, app_id, status="ready", cover_letter="Dear C",
                                 critiques_json='[]', tailoring_json='{"applied": [], "failed": []}')
        return app_id
    monkeypatch.setattr("jobagent.web.app.run_ondemand", fake_run)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    return TestClient(app)


def test_submit_and_poll(client):
    r = client.post("/api/packs", json={"input": "some ad text"})
    assert r.status_code == 200
    app_id = r.json()["application_id"]
    r2 = client.get(f"/api/packs/{app_id}")
    assert r2.status_code == 200
    body = r2.json()
    assert body["cover_letter"] == "Dear C" and body["critiques"] == []
    assert "critiques_json" not in body


def test_generating_pack_omits_raw_json_keys(tmp_path, monkeypatch):
    # run_ondemand never completes, so the row stays "generating" with every
    # *_json column NULL -- the raw keys must still be popped from the body.
    async def hang(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        await asyncio.sleep(3600)
    monkeypatch.setattr("jobagent.web.app.run_ondemand", hang)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    client = TestClient(app)

    r = client.post("/api/packs", json={"input": "x"})
    app_id = r.json()["application_id"]
    r2 = client.get(f"/api/packs/{app_id}")
    assert r2.status_code == 200
    body = r2.json()
    assert body["status"] == "generating"
    for raw in ("analysis_json", "fit_json", "critiques_json", "tailoring_json"):
        assert raw not in body
    assert body["analysis"] is None and body["critiques"] is None


def test_missing_pack_404(client):
    assert client.get("/api/packs/999").status_code == 404


def test_missing_files_404(client):
    r = client.post("/api/packs", json={"input": "x"})
    app_id = r.json()["application_id"]
    assert client.get(f"/api/packs/{app_id}/cv.docx").status_code == 404


def test_unexpected_exception_marks_failed(tmp_path, monkeypatch):
    async def boom(url_or_text, conn, output_root, job_id, app_id, stop_after_scoring=False):
        raise RuntimeError("disk on fire")
    monkeypatch.setattr("jobagent.web.app.run_ondemand", boom)
    app = create_app(tmp_path / "t.db", tmp_path / "out")
    client = TestClient(app)

    r = client.post("/api/packs", json={"input": "x"})
    app_id = r.json()["application_id"]
    r2 = client.get(f"/api/packs/{app_id}")
    assert r2.status_code == 200
    body = r2.json()
    assert body["status"] == "failed"
    assert "unexpected error" in body["error"]
