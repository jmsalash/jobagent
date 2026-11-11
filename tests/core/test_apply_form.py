"""Filling in application forms: the rules hold in code, whatever the model decides."""
from pathlib import Path

import pytest

from jobagent.core import apply_form as af
from jobagent.core.apply_form import FormFiller, ToolRefusal


class FakeLoc:
    def __init__(self, log, item=None): self.log, self.item = log, item or {}
    async def evaluate(self, js): return self.item.get("options", [])
    @property
    def first(self): return self
    async def click(self, **k): self.log.append("click")
    async def fill(self, text, **k): self.log.append(("fill", text))
    async def set_input_files(self, path, **k): self.log.append(("file", Path(path).name))
    async def select_option(self, label=None, **k): self.log.append(("select", label))


class FakeFrame:
    url = "https://jobs.example.com/apply"
    def __init__(self, log, item=None): self.log, self.item = log, item
    def locator(self, sel): return FakeLoc(self.log, self.item)


class FakePage:
    url = "https://jobs.example.com/apply"
    async def wait_for_timeout(self, ms): pass
    async def wait_for_load_state(self, *a, **k): pass


def filler(items, tmp_path=None):
    f = FormFiller(1, "https://jobs.example.com", {"cv": tmp_path / "cv.pdf"} if tmp_path else {})
    f.page, f.done = FakePage(), []
    f.items = {o["ref"]: o for o in items}
    f.frames = {o["ref"]: FakeFrame(f.done, o) for o in items}
    return f


def el(ref, label, **kw):
    return {"ref": ref, "tag": kw.pop("tag", "button"), "role": "", "type": kw.pop("type", ""),
            "label": label, "group": kw.pop("group", ""), **kw}


async def test_it_never_presses_submit():
    f = filler([el(1, "Submit application"), el(2, "Enviar candidatura")])
    f.filled = 1                                        # a form with something in it
    for ref in (1, 2):
        with pytest.raises(ToolRefusal):
            await f.click(ref)
    assert f.done == []


async def test_apply_is_only_the_way_in():
    f = filler([el(1, "Apply now"), el(2, "First name", tag="input", type="text")])
    await f.click(1)                        # opens the form
    await f.fill(2, "Sam")
    with pytest.raises(ToolRefusal):        # now it would send it
        await f.click(1)


async def test_their_questions_and_passwords_are_left_to_them():
    f = filler([el(1, "Password", tag="input", type="password"),
                el(2, "Expected salary", tag="input", type="text"),
                el(3, "Yes", tag="input", type="radio", group="Do you have a disability?"),
                el(4, "I agree to the privacy policy", tag="input", type="checkbox"),
                el(5, "¿Cuál es tu género?", tag="select", options=["Hombre", "Mujer"])])
    with pytest.raises(ToolRefusal):
        await f.fill(1, "secret")
    with pytest.raises(ToolRefusal):
        await f.fill(2, "100000")
    with pytest.raises(ToolRefusal):
        await f.click(3)
    with pytest.raises(ToolRefusal):
        await f.click(4)
    with pytest.raises(ToolRefusal):
        await f.choose(5, "Hombre")
    assert f.done == []


async def test_next_and_ordinary_fields_go_through(tmp_path):
    (tmp_path / "cv.pdf").write_bytes(b"%PDF")
    f = filler([el(1, "Save and Continue"), el(2, "Email", tag="input", type="email"),
                el(3, "Resume", tag="input", type="file")], tmp_path)
    await f.fill(2, "a@b.c")
    await f.click(1)
    assert await f.upload(3, "cv") == "uploaded cv.pdf"
    assert ("fill", "a@b.c") in f.done and ("file", "cv.pdf") in f.done


def test_snapshot_lines_flag_what_is_theirs():
    item = el(7, "Gender", tag="select", options=["Male", "Female"])
    assert af.is_theirs(item) and not af.is_theirs(el(8, "City", tag="input", type="text"))
    assert '[7] select "Gender"' in af._line(item)


async def test_cookie_banners_get_declined():
    f = filler([el(1, "Accept All Cookies"), el(2, "Decline optional cookies")])
    with pytest.raises(ToolRefusal):
        await f.click(1)
    assert await f.click(2) == "clicked [2]"


# ---- What the candidate's settings allow -------------------------------------------

from jobagent.core import apply_settings as st  # noqa: E402


class FakeKeyring:
    def __init__(self): self.store = {}
    def get_password(self, svc, key): return self.store.get((svc, key))
    def set_password(self, svc, key, pw): self.store[(svc, key)] = pw
    def delete_password(self, svc, key): self.store.pop((svc, key), None)


@pytest.fixture
def keyring(monkeypatch):
    k = FakeKeyring()
    monkeypatch.setattr(st, "_keyring", lambda: k)
    return k


def with_settings(items, **changes):
    st.save(changes)
    return filler(items)


async def test_equality_questions_only_ever_get_prefer_not_to_say():
    items = [el(1, "Gender", tag="select", options=["Male", "Female", "Prefer not to say"])]
    f = with_settings(items, decline_equality=True)
    with pytest.raises(ToolRefusal):
        await f.choose(1, "Male")
    f.items[1] = el(1, "Gender", tag="select", options=["Male", "Female", "Prefer not to say"])
    assert "Prefer not to say" in await f.choose(1, "Prefer not to say")
    f = with_settings(items, decline_equality=False)
    with pytest.raises(ToolRefusal):
        await f.choose(1, "Prefer not to say")


async def test_salary_and_consent_follow_the_settings():
    items = [el(1, "Expected salary", tag="input", type="text"),
             el(2, "I agree to the privacy policy", tag="input", type="checkbox")]
    f = with_settings(items, salary="", register=False, submit=False)
    with pytest.raises(ToolRefusal):
        await f.fill(1, "80k")
    with pytest.raises(ToolRefusal):
        await f.click(2)
    f = with_settings(items, salary="Spain EUR 80k", register=True)
    await f.fill(1, "80000")
    await f.click(2)


async def test_submit_only_when_they_asked_for_this_run_and_never_on_linkedin():
    f = filler([el(1, "Submit application")])
    f.filled = 1
    with pytest.raises(ToolRefusal):                    # a plain fill: stops before Submit
        await f.submit(1)
    with pytest.raises(ToolRefusal):
        await f.click(1)                                # never through click, either way
    f.settings["submit"] = True                         # "Fill in and submit" / "Submit it now"
    await f.submit(1)
    assert f.submitted
    f.page.url = "https://www.linkedin.com/jobs/view/1/"
    with pytest.raises(ToolRefusal):
        await f.submit(1)


def test_submitting_is_not_a_setting():
    assert "submit" not in st.save({"submit": True})


async def test_easy_apply_is_never_clicked():
    f = filler([el(1, "Easy Apply")])
    f.page.url = "https://www.linkedin.com/jobs/view/42/"
    with pytest.raises(ToolRefusal, match="Easy Apply"):
        await f.click(1)


async def test_only_the_generic_password_and_only_for_accounts_jobagent_made(keyring):
    items = [el(1, "Password", tag="input", type="password"), el(2, "Confirm password", tag="input", type="password")]
    st.set_default_password("Generic-0ne")
    f = with_settings(items, register=False, email="me@example.com")
    f.page.url = "https://careers.acme.com/register"
    with pytest.raises(ToolRefusal):                      # registering off
        await f.fill_password(1, "register")
    f = with_settings(items, register=True, email="me@example.com")
    f.page.url = "https://careers.acme.com/register"
    with pytest.raises(ToolRefusal, match="already have an account"):   # asked first
        await f.fill_password(1, "register")
    f.asked.add("careers.acme.com")                     # asked; they said carry on
    await f.fill_password(1, "register")
    await f.fill_password(2, "register")
    typed = [x[1] for x in f.done if isinstance(x, tuple) and x[0] == "fill"]
    assert typed == ["Generic-0ne", "Generic-0ne"]
    assert set(keyring.store) == {("jobagent", "__default__")}        # nothing per site
    assert st.account("careers.acme.com")["made_by"] == "jobagent"
    f.page.url = "https://careers.acme.com/login"
    await f.fill_password(1, "sign_in")                   # an account it made: signs in
    f.page.url = "https://jobs.example-corp.com/login"
    with pytest.raises(ToolRefusal, match="sign_in"):     # not one it made: theirs to sign in
        await f.fill_password(1, "sign_in")
    with pytest.raises(ToolRefusal):                      # never into an ordinary field
        f.items[3] = el(3, "Email", tag="input", type="email"); f.frames[3] = f.frames[1]
        await f.fill_password(3, "sign_in")


async def test_a_site_where_they_already_have_an_account_is_never_registered(keyring):
    st.set_default_password("Generic-0ne")
    st.record_account("career5.successfactors.eu?company=examplecorp", "me@example.com", made_by="you")
    f = with_settings([el(1, "Password", tag="input", type="password")], register=True, email="me@example.com")
    f.page.url = "https://career5.successfactors.eu/careersection?company=ExampleCorp&x=1"
    with pytest.raises(ToolRefusal, match="already has an account"):
        await f.fill_password(1, "register")


def test_shared_portals_are_told_apart_by_employer():
    a = st.site_of("https://career5.successfactors.eu/sfcareer/jobreqcareer?jobId=1&company=OtherCo")
    b = st.site_of("https://career5.successfactors.eu/sfcareer/jobreqcareer?jobId=2&company=ExampleCorp")
    assert a != b and a.endswith("company=otherco")
    assert st.site_of("https://www.acme.wd3.myworkdayjobs.com/x") == "acme.wd3.myworkdayjobs.com"


def test_settings_ignore_unknown_keys_and_wrong_types():
    out = st.save({"register": "yes", "decline_equality": False, "hack": 1})
    assert out["register"] is False and out["decline_equality"] is False and "hack" not in out



async def test_a_send_button_on_an_untouched_form_only_opens_it():
    f = filler([el(1, "Enviar candidatura ahora »")])
    assert await f.click(1) == "clicked [1]"


async def test_captchas_are_handed_over():
    f = filler([el(1, "No soy un robot", tag="input", type="checkbox")])
    with pytest.raises(ToolRefusal, match="CAPTCHA"):
        await f.click(1)


async def test_a_long_dropdown_is_searched_in_full():
    countries = [f"Country {i} (+{i})" for i in range(60)] + ["España (+34)"]
    f = filler([el(1, "Prefijo", tag="select", options=countries[:40])])
    f.items[1]["options"] = countries[:40]               # what the page view showed
    f.frames[1].item = {"options": countries}            # what the page really has
    assert await f.choose(1, "España (+34)") == "chose 'España (+34)'"


def test_browser_errors_are_said_in_plain_words():
    assert "didn't respond in time" in af._plain("Locator.click: Timeout 10000ms exceeded.")
    assert af._plain("Page.goto: net::ERR_NETWORK_CHANGED at https://x") == "the page didn't load (err network changed)"
    assert "covered" in af._plain("Element is not visible")
    assert af._plain("") == "unknown error"


def test_steps_are_named_as_they_would_say_them():
    f = filler([el(4, "First name", tag="input", type="text"), el(5, "", tag="button")])
    assert f.name_of(4) == '"First name"' and f.name_of(5) == "a button" and f.name_of(99) == "an element"
