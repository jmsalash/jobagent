import json
import sqlite3
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
  id INTEGER PRIMARY KEY, title TEXT, company TEXT, location TEXT, source TEXT,
  apply_url TEXT, description TEXT, first_seen TEXT DEFAULT CURRENT_TIMESTAMP,
  raw_json TEXT DEFAULT '{}');
CREATE TABLE IF NOT EXISTS analyses (
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), analysis_json TEXT,
  fit_json TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY, job_id INTEGER REFERENCES jobs(id), status TEXT,
  cv_path TEXT, pdf_path TEXT, cover_letter TEXT, critiques_json TEXT,
  tailoring_json TEXT, error TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP, updated TEXT);
"""

APP_FIELDS = {"status", "cv_path", "pdf_path", "cover_letter", "critiques_json",
              "tailoring_json", "error", "notes", "stage", "stage_no", "stage_total",
              "started", "duration_seconds", "level", "language", "salary", "salary_estimate"}


def connect(path: Path | str) -> sqlite3.Connection:
    conn = sqlite3.connect(str(path), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _migrate(conn)
    return conn


def create_job(conn, *, title: str, company: str, location: str, source: str,
               apply_url: str, description: str, raw_json: str = "{}") -> int:
    cur = conn.execute(
        "INSERT INTO jobs (id, title, company, location, source, apply_url, description, raw_json)"
        " VALUES (?,?,?,?,?,?,?,?)",
        (_next_id(conn, "jobs"), title, company, location, source, apply_url, description,
         raw_json))
    conn.commit()
    return cur.lastrowid


def mark_started(conn, app_id: int) -> None:
    """Stamp the moment work actually began, which is when the pack left the queue and a
    worker picked it up, not when they pressed the button. Everything the UI says about
    elapsed time and time remaining is measured from here."""
    conn.execute("UPDATE applications SET started = CURRENT_TIMESTAMP, "
                 "duration_seconds = NULL WHERE id = ?", (app_id,))
    conn.commit()


def elapsed_seconds(conn, app_id: int) -> int | None:
    """Seconds since `mark_started`, or None if this run was never stamped (rows that
    predate the column). SQLite does the arithmetic so both sides use its clock."""
    row = conn.execute(
        "SELECT CAST(strftime('%s','now') AS INTEGER) - CAST(strftime('%s', started) AS INTEGER)"
        " AS secs FROM applications WHERE id = ? AND started IS NOT NULL",
        (app_id,)).fetchone()
    return row["secs"] if row and row["secs"] is not None else None


def typical_duration(conn, sample: int = 10) -> int | None:
    """Median seconds a pack has actually taken here, from the last `sample` that
    finished. None until enough have, because an estimate drawn from one run is worse
    than saying nothing. Median, not mean, so a single stalled run does not move it."""
    rows = [r["duration_seconds"] for r in conn.execute(
        "SELECT duration_seconds FROM applications WHERE duration_seconds > 0 "
        "ORDER BY id DESC LIMIT ?", (sample,))]
    if len(rows) < 3:
        return None
    rows.sort()
    return rows[len(rows) // 2]


def set_apply_url(conn, job_id: int, url: str) -> None:
    """Set (or clear) the link to the original ad.

    On-demand submissions before 2026-08-25 21:00 stored the pasted link nowhere: it was
    handed to the pipeline and dropped, and `fetch_ad` strips URLs out of the page text
    it keeps, so those rows cannot be repaired from anything on disk. This is how they,
    and any future gap, get their link back.
    """
    url = (url or "").strip()
    if url and not url.lower().startswith(("http://", "https://")):
        raise ValueError("an ad link must start with http:// or https://")
    conn.execute("UPDATE jobs SET apply_url = ? WHERE id = ?", (url, job_id))
    conn.commit()


def save_analysis(conn, job_id: int, analysis_json: str, fit_json: str) -> int:
    cur = conn.execute(
        "INSERT INTO analyses (job_id, analysis_json, fit_json) VALUES (?,?,?)",
        (job_id, analysis_json, fit_json))
    conn.commit()
    return cur.lastrowid


_ID_FLOOR_TABLES = ("jobs", "applications")


def _next_id(conn, table: str) -> int:
    """The next id for `table`, never one that has been used before.

    SQLite hands an INTEGER PRIMARY KEY the highest existing rowid plus one, so deleting
    the newest row makes the next insert reuse its id. That was harmless until
    applications could be deleted: application ids name output directories, download
    URLs and the ids the On demand page keeps in localStorage, so a recycled id makes a
    stale reference quietly resolve to a different job. Observed for real, one delete and
    one submit apart. The floor rises on every delete and never falls.
    """
    assert table in _ID_FLOOR_TABLES, table  # never interpolate an outside string here
    live = conn.execute(f"SELECT COALESCE(MAX(id), 0) AS m FROM {table}").fetchone()["m"]
    row = conn.execute("SELECT next_id FROM id_floor WHERE table_name = ?", (table,)).fetchone()
    return max(live, row["next_id"] if row else 0) + 1


def _raise_id_floor(conn, table: str, used_id: int) -> None:
    conn.execute(
        "INSERT INTO id_floor (table_name, next_id) VALUES (?,?) "
        "ON CONFLICT(table_name) DO UPDATE SET next_id = MAX(next_id, excluded.next_id)",
        (table, used_id))


def create_application(conn, job_id: int, status: str) -> int:
    cur = conn.execute("INSERT INTO applications (id, job_id, status) VALUES (?,?,?)",
                       (_next_id(conn, "applications"), job_id, status))
    conn.commit()
    return cur.lastrowid


def update_application(conn, app_id: int, **fields) -> None:
    unknown = set(fields) - APP_FIELDS
    if unknown:
        raise ValueError(f"unknown application fields: {unknown}")
    field_sets = [f"{k} = ?" for k in fields]
    field_sets.append("updated = CURRENT_TIMESTAMP")
    sets = ", ".join(field_sets)
    conn.execute(
        f"UPDATE applications SET {sets} WHERE id = ?",
        (*fields.values(), app_id))
    conn.commit()


def get_application(conn, app_id: int) -> dict | None:
    row = conn.execute(
        """SELECT a.*, j.title, j.company, j.source, j.apply_url,
                  an.analysis_json, an.fit_json
           FROM applications a JOIN jobs j ON j.id = a.job_id
           LEFT JOIN analyses an ON an.job_id = j.id
           WHERE a.id = ? ORDER BY an.id DESC LIMIT 1""",
        (app_id,)).fetchone()
    return dict(row) if row else None


PHASE2_SCHEMA = """
CREATE TABLE IF NOT EXISTS search_profiles (
  id INTEGER PRIMARY KEY, name TEXT UNIQUE, queries_json TEXT DEFAULT '[]',
  countries_json TEXT DEFAULT '["gb"]', min_salary INTEGER,
  salary_disclosed_only INTEGER DEFAULT 0,
  employment_types_json TEXT DEFAULT '["full_time","contract"]',
  remote_only INTEGER DEFAULT 0, sources_json TEXT DEFAULT '[]',
  fit_threshold INTEGER DEFAULT 70, max_analyze INTEGER DEFAULT 25,
  interval_minutes INTEGER DEFAULT 1440, active INTEGER DEFAULT 1,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS companies (
  id INTEGER PRIMARY KEY, name TEXT, ats_type TEXT, board_token TEXT,
  active INTEGER DEFAULT 1);
CREATE TABLE IF NOT EXISTS runs (
  id INTEGER PRIMARY KEY, profile_id INTEGER REFERENCES search_profiles(id),
  started TEXT DEFAULT CURRENT_TIMESTAMP, finished TEXT,
  counts_json TEXT DEFAULT '{}', errors_json TEXT DEFAULT '[]');
CREATE TABLE IF NOT EXISTS preferences (
  id INTEGER PRIMARY KEY, text TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS evidence (
  id INTEGER PRIMARY KEY, text TEXT, application_id INTEGER,
  scope TEXT DEFAULT 'career',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS id_floor (table_name TEXT PRIMARY KEY, next_id INTEGER);
-- At most one pending proposal at a time, by construction. Each one is a whole-file
-- rewrite of career.md, so two generated against the same starting text would discard
-- each other's work the moment both were approved. A new claim regenerates the pending
-- proposal from the current record plus everything still waiting, rather than queueing
-- a second one beside it.
CREATE TABLE IF NOT EXISTS career_proposals (
  id INTEGER PRIMARY KEY, proposed TEXT, based_on TEXT, claim_ids TEXT,
  status TEXT DEFAULT 'proposed', error TEXT,
  created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS master_proposals (
  id INTEGER PRIMARY KEY, evidence_id INTEGER, master TEXT, kind TEXT,
  old_text TEXT, new_text TEXT, rationale TEXT, status TEXT DEFAULT 'proposed',
  created TEXT DEFAULT CURRENT_TIMESTAMP);
"""

_JOBS_NEW_COLS = [
    ("country", "TEXT"), ("salary_min", "INTEGER"), ("salary_max", "INTEGER"),
    ("salary_currency", "TEXT"), ("salary_disclosed", "INTEGER DEFAULT 0"),
    ("remote_policy", "TEXT"), ("employment_type", "TEXT"), ("dedupe_key", "TEXT"),
    ("filtered_reason", "TEXT"), ("job_state", "TEXT DEFAULT 'new'"),
    ("profile_id", "INTEGER"),
    # A model-free score, so every job has an ordering even when the run's analyse budget
    # never reaches it. This is what decides which jobs get the expensive call, and the
    # sort key for browsing the ones that did not.
    ("rank_score", "INTEGER"), ("rank_why", "TEXT"),
    # Location normalised for filtering. The raw `location` column holds whatever the
    # adapter said, which was 329 distinct strings for a couple of dozen real places, so
    # it can be displayed but never filtered on. See core/place.py.
    ("city", "TEXT"), ("city_key", "TEXT"), ("country_norm", "TEXT"),
    # The run that spent a model call scoring this job, or NULL for a link they pasted.
    #
    # Stamped once, when the score is saved, and never rewritten. It has to live on the
    # job rather than on the analysis because the Challenge flow writes a fresh analysis
    # row against the stored ad, and keying off that would make a job a run found read as
    # something they pasted the moment they argued with a critic. It is not `profile_id`
    # either: a job first fetched under run 2 can sit in the backlog until run 5 has the
    # budget to look at it, and the run that matters is the one that surfaced it to them.
    ("scored_run_id", "INTEGER"),
]

_APPLICATIONS_NEW_COLS = [
    ("notes", "TEXT"), ("stage", "TEXT"),
    # Progress: which numbered step of how many, when the run began, and how long a
    # finished run took. The last one is what lets a running pack say "usually about
    # six minutes" from their own history rather than from a number someone guessed.
    ("stage_no", "INTEGER"), ("stage_total", "INTEGER"),
    ("started", "TEXT"), ("duration_seconds", "INTEGER"),
    # The quality level the CV was made at: low, mid or high (see core/pipeline.py).
    ("level", "TEXT"),
    # The language the CV and letter are written in: "" follows the ad, or a code such
    # as "es" that they chose. See core/translate.py.
    ("language", "TEXT"),
    # What they will ask for in this job (their words), and the estimate shown as a
    # suggestion under it: {"text": ..., "basis": ...} as JSON. See core/salary.py.
    ("salary", "TEXT"),
    ("salary_estimate", "TEXT"),
]

PROFILE_FIELDS = {"name", "queries_json", "countries_json", "min_salary",
                  "salary_disclosed_only", "employment_types_json", "remote_only",
                  "sources_json", "fit_threshold", "max_analyze", "interval_minutes",
                  "active"}


def _migrate(conn: sqlite3.Connection) -> None:
    conn.executescript(PHASE2_SCHEMA)
    existing = {r["name"] for r in conn.execute("PRAGMA table_info(jobs)")}
    for col, decl in _JOBS_NEW_COLS:
        if col not in existing:
            conn.execute(f"ALTER TABLE jobs ADD COLUMN {col} {decl}")
    conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(dedupe_key)")
    existing_apps = {r["name"] for r in conn.execute("PRAGMA table_info(applications)")}
    for col, decl in _APPLICATIONS_NEW_COLS:
        if col not in existing_apps:
            conn.execute(f"ALTER TABLE applications ADD COLUMN {col} {decl}")
    existing_evidence = {r["name"] for r in conn.execute("PRAGMA table_info(evidence)")}
    if "scope" not in existing_evidence:
        conn.execute("ALTER TABLE evidence ADD COLUMN scope TEXT")
    # Whether this fact has been written into career.md. A career fact reaches every
    # prompt the moment they say it, so this is not about whether it counts; it is about
    # whether it has been made permanent in the golden source, or is still only a row
    # in a database that no CV would survive the loss of.
    if "in_record" not in existing_evidence:
        conn.execute("ALTER TABLE evidence ADD COLUMN in_record INTEGER DEFAULT 0")
    # Backfill, explicitly rather than by column default. Evidence predating this column
    # was entered by challenging one pack, and much of it is about that one ad ("their
    # site says the role is remote", "for that salary I would commute"). Scoping those to
    # the application they came from is the conservative reading: a job-specific remark
    # that leaks into every future score is far more damaging than a career fact that has
    # to be promoted by hand. A legacy row with no application was added programmatically
    # as a standing fact, so it stays career-scoped.
    conn.execute("UPDATE evidence SET scope = 'job' "
                 "WHERE scope IS NULL AND application_id IS NOT NULL")
    conn.execute("UPDATE evidence SET scope = 'career' WHERE scope IS NULL")
    conn.commit()


def upsert_job(conn, *, dedupe_key, title, company, location, source, apply_url,
               description, country=None, salary_min=None, salary_max=None,
               salary_currency=None, salary_disclosed=0, remote_policy=None,
               employment_type=None, raw_json="{}", profile_id: int | None = None):
    row = conn.execute("SELECT id FROM jobs WHERE dedupe_key = ?", (dedupe_key,)).fetchone()
    if row:
        return row["id"], False
    cur = conn.execute(
        """INSERT INTO jobs (id, dedupe_key, title, company, location, source, apply_url,
           description, country, salary_min, salary_max, salary_currency,
           salary_disclosed, remote_policy, employment_type, raw_json, profile_id)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
        (_next_id(conn, "jobs"), dedupe_key, title, company, location, source, apply_url,
         description, country, salary_min, salary_max, salary_currency, salary_disclosed,
         remote_policy, employment_type, raw_json, profile_id))
    conn.commit()
    return cur.lastrowid, True


def set_job_scored_run(conn, job_id: int, run_id: int) -> None:
    """Record which run scored this job. Only ever set on a job that had none, so a
    re-score long after the fact cannot reattribute a job to a different run."""
    conn.execute("UPDATE jobs SET scored_run_id = ? WHERE id = ? AND scored_run_id IS NULL",
                 (run_id, job_id))
    conn.commit()


def set_job_state(conn, job_id, state, filtered_reason=None):
    conn.execute("UPDATE jobs SET job_state = ?, filtered_reason = ? WHERE id = ?",
                 (state, filtered_reason, job_id))
    conn.commit()


def create_profile(conn, **cols):
    unknown = set(cols) - PROFILE_FIELDS
    if unknown:
        raise ValueError(f"unknown profile fields: {unknown}")
    keys = ", ".join(cols)
    marks = ",".join("?" * len(cols))
    cur = conn.execute(f"INSERT INTO search_profiles ({keys}) VALUES ({marks})",
                       tuple(cols.values()))
    conn.commit()
    return cur.lastrowid


def get_profile(conn, profile_id):
    row = conn.execute("SELECT * FROM search_profiles WHERE id = ?", (profile_id,)).fetchone()
    return dict(row) if row else None


def list_profiles(conn):
    return [dict(r) for r in conn.execute("SELECT * FROM search_profiles ORDER BY id")]


def update_profile(conn, profile_id, **cols):
    unknown = set(cols) - PROFILE_FIELDS
    if unknown:
        raise ValueError(f"unknown profile fields: {unknown}")
    sets = ", ".join(f"{k} = ?" for k in cols)
    conn.execute(f"UPDATE search_profiles SET {sets} WHERE id = ?",
                 (*cols.values(), profile_id))
    conn.commit()


def create_company(conn, *, name, ats_type, board_token, active=1):
    cur = conn.execute(
        "INSERT INTO companies (name, ats_type, board_token, active) VALUES (?,?,?,?)",
        (name, ats_type, board_token, active))
    conn.commit()
    return cur.lastrowid


def list_companies(conn, active_only=True):
    q = "SELECT * FROM companies" + (" WHERE active = 1" if active_only else "")
    return [dict(r) for r in conn.execute(q + " ORDER BY id")]


def create_run(conn, profile_id):
    cur = conn.execute("INSERT INTO runs (profile_id) VALUES (?)", (profile_id,))
    conn.commit()
    return cur.lastrowid


def finish_run(conn, run_id, counts_json, errors_json):
    conn.execute(
        "UPDATE runs SET finished = CURRENT_TIMESTAMP, counts_json = ?, errors_json = ? WHERE id = ?",
        (counts_json, errors_json, run_id))
    conn.commit()


def close_interrupted_runs(conn) -> int:
    """Finish any run left open by a process that is no longer here.

    A run only ever finishes from inside the process that started it, so a row still
    open at startup belongs to a process that died mid-run: a restart, a crash, a
    machine going to sleep. Nothing else will ever close it. Left alone it wedges the
    dashboard in two ways at once. The profile reads as permanently running, and the
    source list falls back to the last run that DID finish, which can be days old, so a
    source installed since then still reports itself missing. Returns how many were
    closed so a caller can log it."""
    rows = conn.execute("SELECT id FROM runs WHERE finished IS NULL").fetchall()
    for r in rows:
        conn.execute(
            """UPDATE runs SET finished = CURRENT_TIMESTAMP,
                   counts_json = COALESCE(NULLIF(counts_json, ''), '{}'),
                   errors_json = ? WHERE id = ?""",
            (json.dumps(["run interrupted: the app stopped before this run finished"]),
             r["id"]))
    conn.commit()
    return len(rows)


def list_runs(conn, profile_id=None, limit=20):
    """Recent runs, each with how many jobs it scored and how many of those are still
    waiting on them.

    The counts are what let the run picker say "Run 5 · 28 Aug · 12 to decide" rather
    than making them open a run to find out whether it left them anything. `counts_json`
    already holds a "scored" total, but it is what the run believed at the time; these
    are read back from the jobs themselves, so a merged duplicate or a pack built since
    is reflected.
    """
    marks = ",".join("?" * len(HANDLED_STATUSES))
    query = f"""
        SELECT r.*,
               (SELECT COUNT(*) FROM jobs j WHERE j.scored_run_id = r.id) AS scored_count,
               (SELECT COUNT(*) FROM jobs j
                  LEFT JOIN applications a ON a.id = (
                    SELECT id FROM applications WHERE job_id = j.id ORDER BY id DESC LIMIT 1)
                 WHERE j.scored_run_id = r.id
                   AND COALESCE(a.status, '') NOT IN ({marks})) AS open_count
        FROM runs r"""
    params: list = list(HANDLED_STATUSES)
    if profile_id:
        query += " WHERE r.profile_id = ?"
        params.append(profile_id)
    query += " ORDER BY r.id DESC LIMIT ?"
    params.append(limit)
    return [dict(r) for r in conn.execute(query, params)]


def backfill_scored_runs(conn) -> int:
    """Attribute already-scored jobs to the run that was going when they were scored.

    Jobs scored before `scored_run_id` existed carry nothing, so a run picker built on
    the column would open on an empty "latest run" and hide their whole history behind
    "Pasted by me". The only evidence left of which run scored what is the timestamps,
    and they are enough: runs do not overlap, so an analysis written between a run's
    start and finish belongs to that run.

    Matches the FIRST analysis for a job, not the newest. Challenging a critic writes a
    fresh analysis row days later, and matching on that would move a job the run found
    into whichever run happened to be going when they argued with it. A job scored outside
    every window stays NULL, which is the right answer: they pasted it themselves. Returns
    how many were filled in; running it again fills in none.
    """
    filled = conn.execute("""
        UPDATE jobs SET scored_run_id = (
            SELECT r.id FROM runs r
             WHERE r.finished IS NOT NULL
               AND (SELECT MIN(an.created) FROM analyses an WHERE an.job_id = jobs.id)
                   BETWEEN r.started AND r.finished
             LIMIT 1)
        WHERE scored_run_id IS NULL
          AND EXISTS (SELECT 1 FROM analyses an WHERE an.job_id = jobs.id)
          AND (SELECT r.id FROM runs r
                WHERE r.finished IS NOT NULL
                  AND (SELECT MIN(an.created) FROM analyses an WHERE an.job_id = jobs.id)
                      BETWEEN r.started AND r.finished
                LIMIT 1) IS NOT NULL""").rowcount
    conn.commit()
    return filled


def add_preference(conn, text):
    cur = conn.execute("INSERT INTO preferences (text) VALUES (?)", (text,))
    conn.commit()
    return cur.lastrowid


def list_preferences(conn):
    return [r["text"] for r in conn.execute("SELECT text FROM preferences ORDER BY id")]


# "archived" is not a scope anything reads. It is where a job-scoped note goes when its
# application is deleted: worthless to scoring, but they typed it, so it is kept where he
# can see it and promote it rather than destroyed. This exists because the opposite
# happened: a conservative migration filed their real career facts as job-scoped, deleting
# those applications took the facts with them, and they lost work they had done twice.
EVIDENCE_SCOPES = ("career", "job", "archived")
READABLE_SCOPES = ("career", "job")


def add_evidence(conn, text, application_id=None, scope="career") -> int:
    """Record one thing they have told the system about themselves.

    `scope` decides who reads it. "career" is a durable fact about their background that
    applies to every future job; "job" is something true only of the ad it was entered
    against ("their site says this one is remote"), and must never reach another job's
    scoring or another pack's critics.
    """
    if scope not in EVIDENCE_SCOPES:
        raise ValueError(f"unknown evidence scope: {scope!r}")
    # A job-scoped row is read only through the application it belongs to, so one with
    # no application is a silent sink: stored, displayed, and reachable by nothing.
    if scope == "job" and application_id is None:
        raise ValueError("job-scoped evidence needs the application it was entered against")
    if scope == "archived":
        raise ValueError("archived is where deleted applications' notes go, not a scope to enter")
    cur = conn.execute("INSERT INTO evidence (text, application_id, scope) VALUES (?,?,?)",
                       (text, application_id, scope))
    conn.commit()
    return cur.lastrowid


def list_evidence(conn) -> list[dict]:
    """Every piece of evidence, for display. Job-scoped rows carry the company and title
    they belong to, so the Profiles list can say which ad a remark was about instead of
    presenting it as something the system knows about them generally."""
    rows = conn.execute(
        """SELECT e.id, e.text, e.application_id, e.scope, e.created,
                  COALESCE(e.in_record, 0) AS in_record,
                  j.company AS job_company, j.title AS job_title
           FROM evidence e
           LEFT JOIN applications a ON a.id = e.application_id
           LEFT JOIN jobs j ON j.id = a.job_id
           ORDER BY e.id""")
    return [dict(r) for r in rows]


def evidence_for_application(conn, application_id) -> list[str]:
    """The evidence a pack for this application may see: every durable career fact, plus
    the job-scoped remarks entered against THIS application and no other."""
    rows = conn.execute(
        "SELECT text FROM evidence WHERE scope = 'career' OR application_id = ? ORDER BY id",
        (application_id,))
    return [r["text"] for r in rows]


def career_evidence(conn) -> list[str]:
    """Durable facts only. Used where there is no single application in view, such as
    scoring a run's worth of freshly fetched jobs."""
    rows = conn.execute("SELECT text FROM evidence WHERE scope = 'career' ORDER BY id")
    return [r["text"] for r in rows]


# in_record: 0 waiting to reach career.md, 1 written into it, -1 they said no.
# Declined claims still count everywhere else. They are saying "do not put this in the
# permanent record", not "I did not do this".
RECORD_PENDING, RECORD_IN, RECORD_DECLINED = 0, 1, -1


def replace_career_proposal(conn, *, proposed, based_on, claim_ids, error=None) -> int:
    """Store the one pending proposal, discarding any earlier one it supersedes."""
    conn.execute("DELETE FROM career_proposals WHERE status = 'proposed'")
    cur = conn.execute(
        "INSERT INTO career_proposals (proposed, based_on, claim_ids, error) VALUES (?,?,?,?)",
        (proposed, based_on, json.dumps(list(claim_ids)), error))
    conn.commit()
    return cur.lastrowid


def get_career_proposal(conn) -> dict | None:
    row = conn.execute(
        "SELECT * FROM career_proposals WHERE status = 'proposed' ORDER BY id DESC LIMIT 1"
    ).fetchone()
    if row is None:
        return None
    out = dict(row)
    out["claim_ids"] = json.loads(out.get("claim_ids") or "[]")
    return out


def close_career_proposal(conn, proposal_id, status) -> None:
    conn.execute("UPDATE career_proposals SET status = ? WHERE id = ?", (status, proposal_id))
    conn.commit()


def set_record_state(conn, evidence_ids, state) -> None:
    ids = list(evidence_ids)
    if not ids:
        return
    conn.execute(f"UPDATE evidence SET in_record = ? WHERE id IN ({','.join('?' * len(ids))})",
                 [state, *ids])
    conn.commit()


def pending_record_claims(conn) -> list[dict]:
    """Career facts they have given the system that career.md does not carry yet.

    They already reach every score, critique and CV. This is the queue for folding them
    into the golden source, so they never has to say the same thing twice."""
    rows = conn.execute(
        "SELECT id, text, created FROM evidence "
        "WHERE scope = 'career' AND COALESCE(in_record, 0) = 0 ORDER BY id")
    return [dict(r) for r in rows]


def mark_in_record(conn, evidence_ids) -> None:
    set_record_state(conn, evidence_ids, RECORD_IN)


def set_evidence_scope(conn, evidence_id, scope) -> None:
    if scope not in EVIDENCE_SCOPES:
        raise ValueError(f"unknown evidence scope: {scope!r}")
    row = conn.execute("SELECT application_id FROM evidence WHERE id = ?",
                       (evidence_id,)).fetchone()
    if row is None:
        raise ValueError(f"no such evidence: {evidence_id}")
    if scope == "job" and row["application_id"] is None:
        raise ValueError("this fact was not entered against a job, so it cannot be "
                         "narrowed to one")
    conn.execute("UPDATE evidence SET scope = ? WHERE id = ?", (scope, evidence_id))
    conn.commit()


def delete_evidence(conn, evidence_id) -> None:
    conn.execute("DELETE FROM evidence WHERE id = ?", (evidence_id,))
    conn.commit()


def add_proposal(conn, *, evidence_id, master, kind, old_text, new_text, rationale) -> int:
    cur = conn.execute(
        """INSERT INTO master_proposals (evidence_id, master, kind, old_text, new_text, rationale)
           VALUES (?,?,?,?,?,?)""",
        (evidence_id, master, kind, old_text, new_text, rationale))
    conn.commit()
    return cur.lastrowid


def list_proposals(conn, status='proposed') -> list[dict]:
    rows = conn.execute(
        "SELECT * FROM master_proposals WHERE status = ? ORDER BY id DESC", (status,))
    return [dict(r) for r in rows]


def get_proposal(conn, proposal_id) -> dict | None:
    row = conn.execute("SELECT * FROM master_proposals WHERE id = ?", (proposal_id,)).fetchone()
    return dict(row) if row else None


def set_proposal_status(conn, proposal_id, status) -> None:
    conn.execute("UPDATE master_proposals SET status = ? WHERE id = ?", (status, proposal_id))
    conn.commit()


def set_job_rank(conn, job_id: int, score: int, why: list[str]) -> None:
    conn.execute("UPDATE jobs SET rank_score = ?, rank_why = ? WHERE id = ?",
                 (int(score), json.dumps(why or []), job_id))
    conn.commit()


# Imported as plain numbers rather than at call time: this module must not depend on
# core/, and the two definitions are pinned together by a test that fails if they drift.
_HOUR_CEIL, _DAY_CEIL, _HOURS, _DAYS = 200, 5000, 1800, 220


def set_job_place(conn, job_id: int, city: str | None, city_key: str | None,
                  country: str | None) -> None:
    conn.execute("UPDATE jobs SET city = ?, city_key = ?, country_norm = ? WHERE id = ?",
                 (city, city_key, country, job_id))
    conn.commit()


def _place_clauses(city: str, country: str, remote: str, employment: str,
                   min_salary: int | None) -> tuple[list[str], list]:
    """The filter half of the browse query, shared by the listing and its facet counts so
    the two can never disagree about what a filter means."""
    where: list[str] = []
    params: list = []
    if city:
        # "unknown" is a real answer here: 226 of 960 ads name a country and no city, and
        # hiding them behind a city filter would lose them entirely.
        if city == "unknown":
            where.append("(city_key IS NULL OR city_key = '')")
        else:
            where.append("city_key = ?")
            params.append(city)
    if country:
        if country == "unknown":
            where.append("(country_norm IS NULL OR country_norm = '')")
        else:
            where.append("country_norm = ?")
            params.append(country)
    if remote:
        where.append("COALESCE(remote_policy, 'unclear') = ?")
        params.append(remote)
    if employment:
        where.append("COALESCE(employment_type, 'unclear') = ?")
        params.append(employment)
    if min_salary:
        # Only ads that actually name a number can satisfy a pay floor. An ad that names
        # none is neither above nor below it, so it is excluded from this filter rather
        # than assumed either way, and the UI says so.
        #
        # The CASE mirrors core/rank.annualise exactly: adapters record no period, so a
        # 450 in this column is a day rate and comparing it raw against an annual floor
        # excluded every contract role in the database.
        where.append(f"""salary_disclosed = 1 AND (
            CASE
              WHEN MAX(COALESCE(salary_max,0), COALESCE(salary_min,0)) < {_HOUR_CEIL}
                THEN MAX(COALESCE(salary_max,0), COALESCE(salary_min,0)) * {_HOURS}
              WHEN MAX(COALESCE(salary_max,0), COALESCE(salary_min,0)) < {_DAY_CEIL}
                THEN MAX(COALESCE(salary_max,0), COALESCE(salary_min,0)) * {_DAYS}
              ELSE MAX(COALESCE(salary_max,0), COALESCE(salary_min,0))
            END) >= ?""")
        params.append(int(min_salary))
    return where, params


CITY_FACET_LIMIT = 60


def job_facets(conn, *, profile_id: int | None = None, country: str = "") -> dict:
    """The values each filter can actually take, with counts, so the UI offers real
    options rather than a guess at what the data contains.

    `country` narrows the city list. Offering all 261 cities regardless of the chosen
    country meant scrolling past every British town to reach Barcelona, and let them pick
    a pair that can only ever return nothing.
    """
    base = "FROM jobs WHERE 1=1"
    params: list = []
    if profile_id is not None:
        base += " AND profile_id = ?"
        params.append(profile_id)

    def group(expr: str) -> list[dict]:
        rows = conn.execute(
            f"SELECT {expr} AS v, COUNT(*) AS n {base} GROUP BY v ORDER BY n DESC", params)
        return [{"value": r["v"], "count": r["n"]} for r in rows]

    city_base, city_params = base, list(params)
    if country:
        if country == "unknown":
            city_base += " AND (country_norm IS NULL OR country_norm = '')"
        else:
            city_base += " AND country_norm = ?"
            city_params.append(country)

    # Chosen by count so the list is the places that actually have jobs, then sorted by
    # name so it can be scanned. Picking by name would drop a busy city off the end.
    rows = conn.execute(
        f"""SELECT COALESCE(NULLIF(city_key, ''), 'unknown') AS v,
                   COALESCE(MAX(city), 'Country only') AS label, COUNT(*) AS n
            {city_base} GROUP BY v ORDER BY n DESC LIMIT ?""",
        (*city_params, CITY_FACET_LIMIT)).fetchall()
    cities = [{"value": r["v"], "label": r["label"], "count": r["n"]} for r in rows]
    # Sorted on the folded key, not the display label: lowercasing alone leaves "Álava"
    # after "Zaragoza", because the accented character sorts above every plain letter.
    # "Country only" is not a place, so it sits at the end rather than under C.
    cities.sort(key=lambda c: (c["value"] == "unknown", c["value"]))

    countries = group("COALESCE(NULLIF(country_norm, ''), 'unknown')")
    countries.sort(key=lambda c: (c["value"] == "unknown", c["value"]))

    return {
        "cities": cities,
        "countries": countries,
        "remote": group("COALESCE(remote_policy, 'unclear')"),
        "employment": group("COALESCE(employment_type, 'unclear')"),
    }


def list_all_jobs(conn, *, state: str | None = None, profile_id: int | None = None,
                  q: str = "", city: str = "", country: str = "", remote: str = "",
                  employment: str = "", min_salary: int | None = None,
                  limit: int = 200, offset: int = 0, sort: str = "rank",
                  direction: str = "desc") -> tuple[list[dict], int]:
    """Every job, ranked, whatever the run did or did not do with it.

    The queue only ever showed what survived to a score, which on this data was 34 rows
    out of 952: the rest were filtered on a rule or never reached under the analyse
    budget, and were invisible either way. Returns the page plus the total so the caller
    can say how much it is not showing.
    """
    where = ["1=1"]
    params: list = []
    if state:
        where.append("job_state = ?")
        params.append(state)
    if profile_id is not None:
        where.append("profile_id = ?")
        params.append(profile_id)
    if q.strip():
        where.append("(LOWER(title) LIKE ? OR LOWER(company) LIKE ?)")
        like = f"%{q.strip().lower()}%"
        params += [like, like]
    place_where, place_params = _place_clauses(city, country, remote, employment, min_salary)
    where += place_where
    params += place_params
    clause = " AND ".join(where)
    total = conn.execute(f"SELECT COUNT(*) AS n FROM jobs WHERE {clause}", params).fetchone()["n"]
    # NULLs last: rows that predate ranking sort below everything scored, rather than
    # silently taking the top of the list.
    rows = conn.execute(
        f"""SELECT j.*, an.fit_json,
                   a.id AS application_id, a.status AS application_status
            FROM jobs j
            LEFT JOIN analyses an ON an.id = (
                SELECT MAX(id) FROM analyses WHERE job_id = j.id)
            LEFT JOIN applications a ON a.id = (
                SELECT MAX(id) FROM applications WHERE job_id = j.id)
            WHERE {clause}
            ORDER BY {_order(sort, direction)}
            LIMIT ? OFFSET ?""",
        (*params, limit, offset)).fetchall()
    return [dict(r) for r in rows], total


# The columns the list of every job can be sorted on. Fixed SQL only: the requested
# column picks an entry here and is never put into the query itself.
_SORTS = {
    "rank": "j.rank_score",
    "title": "LOWER(j.title)",
    "company": "LOWER(j.company)",
    "where": "LOWER(COALESCE(NULLIF(j.city, ''), j.country_norm))",
    "fit": "json_extract(an.fit_json, '$.score')",
    "screening": "json_extract(an.fit_json, '$.screening_score')",
    "stage": """CASE COALESCE(a.status, j.job_state)
                  WHEN 'filtered' THEN 0 WHEN 'new' THEN 1 WHEN 'analysis_failed' THEN 1
                  WHEN 'analyzed' THEN 2 WHEN 'scored' THEN 2 WHEN 'pending' THEN 2
                  WHEN 'generating' THEN 2 WHEN 'failed' THEN 2 WHEN 'cv_failed' THEN 2
                  WHEN 'cancelled' THEN 2 WHEN 'applied' THEN 4 WHEN 'rejected' THEN 4
                  WHEN 'interviewing' THEN 5 WHEN 'offer' THEN 5 ELSE 3 END""",
    "found": "j.id",
}


def _order(sort: str, direction: str) -> str:
    """ORDER BY for the list of every job: empty values last either way, newest breaks ties."""
    expr = _SORTS.get(sort, _SORTS["rank"])
    way = "ASC" if direction == "asc" else "DESC"
    return f"({expr}) IS NULL, ({expr}) {way}, j.id DESC"


def list_jobs_by_state(conn, state: str, limit: int = 200, profile_id: int | None = None) -> list[dict]:
    query = "SELECT * FROM jobs WHERE job_state = ? AND dedupe_key IS NOT NULL"
    params: list = [state]
    if profile_id is not None:
        query += " AND profile_id = ?"
        params.append(profile_id)
    query += " ORDER BY id ASC LIMIT ?"
    params.append(limit)
    rows = conn.execute(query, params)
    return [dict(r) for r in rows]


def list_applications_for_recovery(conn, status):
    """Applications at `status` together with the job's apply_url/description,
    used at startup to resubmit or fail rows stranded by a server restart."""
    rows = conn.execute(
        """SELECT a.id AS app_id, a.job_id, j.apply_url, j.description
           FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.status = ? ORDER BY a.id ASC""", (status,))
    return [dict(r) for r in rows]


def list_applications_by_status(conn, status):
    rows = conn.execute(
        """SELECT a.*, j.title, j.company, j.source, j.apply_url,
                  an.analysis_json, an.fit_json
           FROM applications a JOIN jobs j ON j.id = a.job_id
           LEFT JOIN analyses an ON an.id = (
             SELECT id FROM analyses WHERE job_id = j.id ORDER BY id DESC LIMIT 1)
           WHERE a.status = ? ORDER BY a.id DESC""", (status,))
    return [dict(r) for r in rows]


def delete_application(conn, app_id) -> dict | None:
    """Remove an application and everything that existed only to serve it.

    Returns None when there is no such row, otherwise a summary of what went, so the
    caller can clean up the pack's files and say what happened.

    What survives deliberately:
    - Career-scoped evidence entered while challenging this pack. It is a durable fact
      about them that happens to have been typed here, so it is detached rather than
      dropped. Job-scoped evidence goes, because it only ever meant anything through
      this application.
    - The job row, when it came from an automated run. It belongs to the Scored list and
      to the dedupe index, and deleting it would both lose a scored result and let the
      next run re-fetch the same ad as new. Only an on-demand job, which exists solely
      because they pasted a link, is removed with its application.
    """
    row = conn.execute("SELECT a.job_id, j.source FROM applications a "
                       "JOIN jobs j ON j.id = a.job_id WHERE a.id = ?", (app_id,)).fetchone()
    if row is None:
        return None
    job_id, source = row["job_id"], row["source"]
    # Archived, never deleted. A note about one ad is worthless to scoring once that ad is
    # gone, but they wrote it, and silently destroying what they wrote is how their simulation
    # and computer vision evidence disappeared the first time.
    conn.execute("UPDATE evidence SET scope = 'archived' "
                 "WHERE application_id = ? AND scope = 'job'", (app_id,))
    conn.execute("UPDATE evidence SET application_id = NULL WHERE application_id = ?", (app_id,))
    conn.execute("DELETE FROM applications WHERE id = ?", (app_id,))
    _raise_id_floor(conn, "applications", app_id)
    remaining = conn.execute("SELECT COUNT(*) c FROM applications WHERE job_id = ?",
                             (job_id,)).fetchone()["c"]
    job_removed = False
    if source == "ondemand" and remaining == 0:
        conn.execute("DELETE FROM analyses WHERE job_id = ?", (job_id,))
        conn.execute("DELETE FROM jobs WHERE id = ?", (job_id,))
        _raise_id_floor(conn, "jobs", job_id)
        job_removed = True
    conn.commit()
    return {"application_id": app_id, "job_id": job_id, "job_removed": job_removed}


def critic_notes(conn, limit=200):
    rows = conn.execute(
        """SELECT a.id AS application_id, a.critiques_json, j.company, j.title
           FROM applications a JOIN jobs j ON j.id = a.job_id
           WHERE a.critiques_json IS NOT NULL AND a.critiques_json != ''
           ORDER BY a.id DESC LIMIT ?""", (limit,))
    out = []
    for r in rows:
        try:
            critiques = json.loads(r["critiques_json"])
        except ValueError:
            continue
        if not isinstance(critiques, list):
            continue
        for c in critiques:
            if not isinstance(c, dict):
                continue
            for note in c.get("notes", []):
                if not isinstance(note, str):
                    continue
                out.append({"application_id": r["application_id"], "company": r["company"],
                            "title": r["title"], "critic": c.get("critic", ""),
                            "passed": bool(c.get("passed")), "note": note})
    return out


def get_job(conn, job_id: int) -> dict | None:
    row = conn.execute("SELECT * FROM jobs WHERE id = ?", (job_id,)).fetchone()
    return dict(row) if row else None


def latest_application_for_job(conn, job_id: int) -> int | None:
    """The most recent application for this job, or None. Lets "build the pack" reuse
    the row an on-demand scoring pass already created instead of opening a second
    application for the same ad."""
    row = conn.execute(
        "SELECT id FROM applications WHERE job_id = ? ORDER BY id DESC LIMIT 1",
        (job_id,)).fetchone()
    return row["id"] if row else None


# The Scored screen asks one question: is this job worth a dozen model calls? A job
# whose answer is already recorded is not that question, so it comes off the list.
#
# Deliberately NOT here: "scored", which is exactly where a scoring pass leaves an
# application and is the state this screen exists to act on; and the three failure
# statuses, because a failed pack means no pack exists, the decision is still open, and
# hiding them would strand a job where nothing could reach it.
HANDLED_STATUSES = (
    "generating", "pending",           # a pack is being built right now
    "ready", "queued", "critics_unresolved", "approved", "needs_manual",  # pack exists
    "applied", "interviewing", "offer", "rejected", "rejected_by_me", "expired",  # closed
)

# `run_id=PASTED` means the jobs that belong to no run: the links they pasted into On
# demand. Distinct from run_id=None, which means every run and every paste.
PASTED = "pasted"


def scored_jobs(conn, profile_id=None, min_score=0, run_id=None, include_handled=False):
    """The jobs waiting on their decision, newest first.

    `run_id` narrows to one run, or to `PASTED` for the links they pasted; None is
    everything. `include_handled` brings back the ones they have already dealt with, for
    the "show handled" toggle.
    """
    where = ["j.job_state IN ('analyzed', 'queued')"]
    params: list = []
    if profile_id is not None:
        where.append("j.profile_id = ?")
        params.append(profile_id)
    if run_id == PASTED:
        where.append("j.scored_run_id IS NULL")
    elif run_id is not None:
        where.append("j.scored_run_id = ?")
        params.append(int(run_id))
    if not include_handled:
        marks = ",".join("?" * len(HANDLED_STATUSES))
        where.append(f"COALESCE(a.status, '') NOT IN ({marks})")
        params += list(HANDLED_STATUSES)
    rows = conn.execute(
        f"""SELECT j.*, an.analysis_json, an.fit_json,
                  a.id AS application_id, a.status AS application_status
           FROM jobs j
           JOIN analyses an ON an.id = (
             SELECT id FROM analyses WHERE job_id = j.id ORDER BY id DESC LIMIT 1)
           LEFT JOIN applications a ON a.id = (
             SELECT id FROM applications WHERE job_id = j.id ORDER BY id DESC LIMIT 1)
           WHERE {' AND '.join(where)} ORDER BY j.id DESC""", params)
    out = []
    for r in rows:
        d = dict(r)
        try:
            score = json.loads(d.get("fit_json") or "{}").get("score", 0)
        except ValueError:
            score = 0
        if score >= min_score:
            out.append(d)
    return out
