"""LinkedIn: they search; a button sends one job to jobagent to be scored."""
import asyncio

from fastapi.testclient import TestClient

from jobagent import db
from jobagent.core import linkedin_portal as lp
from jobagent.web import app as app_module

DESC = "Lead the applied AI team. " * 20


class FakeResp:
    ok = True
    async def text(self):
        return f'<div class="show-more-less-html__markup"><p>{DESC}</p></div>'


class FakeCtx:
    def __init__(self): self.asked = []
    class _R:
        def __init__(self, outer): self.outer = outer
        async def get(self, url, **k):
            self.outer.asked.append(url); return FakeResp()
    @property
    def request(self): return FakeCtx._R(self)


def test_a_job_sent_from_linkedin_is_stored_once_and_scored(tmp_path, monkeypatch):
    seen = []

    async def fake_run(text, conn, out, job_id, app_id, stop_after_scoring=False, level=None):
        seen.append((text, stop_after_scoring))
    monkeypatch.setattr(app_module, "run_ondemand", fake_run)
    with TestClient(app_module.create_app(tmp_path / "t.db", tmp_path / "out")):
        add, known = lp.HANDLERS["add"], lp.HANDLERS["known"]
        ctx = FakeCtx()
        r = asyncio.run(add(ctx, {"id": "4012345678", "card": "Head of AI\nAcme\nMadrid", "description": DESC}))
        assert r["ok"] and r["application_id"] and ctx.asked == []      # read from the open page
        again = asyncio.run(add(ctx, {"id": "4012345678", "card": ""}))
        assert again == {"ok": True, "existing": True}
        r2 = asyncio.run(add(ctx, {"id": "4099999999", "card": "Data Lead\nBeta"}))   # from a card
        assert r2["ok"] and ctx.asked == [lp.GUEST.format("4099999999")]
        labels = asyncio.run(known(["4012345678", "4011111111"]))
        assert labels == {"4012345678": "In jobagent"}
    conn = db.connect(tmp_path / "t.db")
    rows = conn.execute("SELECT source, apply_url FROM jobs ORDER BY id").fetchall()
    assert [tuple(r) for r in rows] == [("linkedin", "https://www.linkedin.com/jobs/view/4012345678/"),
                                       ("linkedin", "https://www.linkedin.com/jobs/view/4099999999/")]
    assert all(stop for _t, stop in seen) and seen[0][0].startswith("Head of AI")


def test_job_ids_come_from_links_or_ids():
    assert lp.job_id("https://www.linkedin.com/jobs/view/4012345678/?x=1") == "4012345678"
    assert lp.job_id("12") == ""
