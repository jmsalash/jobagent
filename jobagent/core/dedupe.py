"""Collapse jobs that are the same ad stored more than once.

The dedupe key used to carry the raw location string an adapter happened to send, so
"London" and "London, UK" were two different jobs and a single role listed against two
offices was two more. On real data that left 91 duplicate groups and 138 surplus rows,
five of them in the Scored list, each offering its own pack.

`ingest.base.dedupe_key` no longer does that, which stops new duplicates. This module is
the other half: a one-off pass over what the old key already stored. It merges rather
than deletes, because a duplicate row can carry an application, and an application names
an output directory, a download URL and ids the On demand page holds in localStorage.
Nothing they have generated is destroyed by running this.
"""
import logging

from jobagent import db
from jobagent.core.place import normalise_location
from jobagent.ingest.base import dedupe_key

log = logging.getLogger(__name__)


def job_signature(row: dict) -> str:
    """What this stored job's dedupe key would be under the current rule.

    Computed from the row's own columns rather than read from `dedupe_key`, so it works
    for on-demand jobs, which have no stored key at all, and so a row keyed under the old
    rule is placed by what it IS rather than by what it was once called.
    """
    country = row.get("country_norm")
    if not country:
        country = normalise_location(row.get("location"), row.get("country"))["country"]
    return dedupe_key(row.get("company") or "", row.get("title") or "", country)


def _survivor(conn, ids: list[int]) -> int:
    """Which row of a duplicate group to keep.

    The one they have done the most work against, because that work is what a merge must
    not disturb: the newest application first, then the newest score, and only when a
    group is untouched does it fall back to the row that was seen first.
    """
    def rank(job_id: int) -> tuple:
        app = conn.execute("SELECT MAX(id) AS m FROM applications WHERE job_id = ?",
                           (job_id,)).fetchone()["m"] or 0
        analysis = conn.execute("SELECT MAX(id) AS m FROM analyses WHERE job_id = ?",
                                (job_id,)).fetchone()["m"] or 0
        # Negated id last so that, with nothing else to separate them, the smallest id
        # wins under a plain max().
        return (app, analysis, -job_id)

    return max(ids, key=rank)


def _adopt_unplaceable(signatures: dict[int, str]) -> dict[int, str]:
    """Give a job whose country nothing could read the country its twins name.

    `core.place` reads country tokens, not city names, so an ad giving only "London"
    yields no country at all. That split the same Reka role into two rows, one they had
    applied to and one still offering a pack, which is the duplicate that started this.

    Only ever adopts when there is exactly one country on offer for that company and
    title. Two candidates and it stays where it is: guessing between London and Madrid
    would pick the wrong master CV and the wrong phone number.
    """
    known: dict[str, set[str]] = {}
    for sig in signatures.values():
        stem, country = sig.rsplit("|", 1)
        if country:
            known.setdefault(stem, set()).add(country)
    out = {}
    for job_id, sig in signatures.items():
        stem, country = sig.rsplit("|", 1)
        candidates = known.get(stem, set())
        if not country and len(candidates) == 1:
            sig = f"{stem}|{next(iter(candidates))}"
        out[job_id] = sig
    return out


def merge_duplicate_jobs(conn) -> dict:
    """Merge every duplicate group and rekey the survivors. Returns what it did.

    Safe to run twice: the second pass finds no groups and rekeys nothing.
    """
    rows = [dict(r) for r in conn.execute(
        "SELECT id, company, title, location, country, country_norm, dedupe_key, source"
        " FROM jobs ORDER BY id")]
    signatures = _adopt_unplaceable({r["id"]: job_signature(r) for r in rows})
    groups: dict[str, list[int]] = {}
    for row in rows:
        groups.setdefault(signatures[row["id"]], []).append(row["id"])

    stats = {"groups": 0, "removed": 0, "repointed_applications": 0,
             "repointed_analyses": 0, "rekeyed": 0}
    keyed = {row["id"]: row["dedupe_key"] for row in rows}

    # The unique index has to come off first. A survivor's new key can equal a key some
    # other row still holds at the moment it is written, which the index would reject
    # even though the finished state is unique by construction: one row per signature.
    conn.execute("DROP INDEX IF EXISTS idx_jobs_dedupe")
    try:
        for sig, ids in groups.items():
            if len(ids) < 2:
                continue
            keep = _survivor(conn, ids)
            stats["groups"] += 1
            for loser in ids:
                if loser == keep:
                    continue
                stats["repointed_applications"] += conn.execute(
                    "UPDATE applications SET job_id = ? WHERE job_id = ?",
                    (keep, loser)).rowcount
                stats["repointed_analyses"] += conn.execute(
                    "UPDATE analyses SET job_id = ? WHERE job_id = ?",
                    (keep, loser)).rowcount
                conn.execute("DELETE FROM jobs WHERE id = ?", (loser,))
                # A merged-away id must never be handed out again, for the same reason an
                # application id is not: a stale link would resolve to a different job.
                db._raise_id_floor(conn, "jobs", loser)
                stats["removed"] += 1
                keyed.pop(loser, None)

        for job_id, existing in keyed.items():
            # An on-demand job has no key and must not acquire one. `list_jobs_by_state`
            # uses `dedupe_key IS NOT NULL` to keep pasted links out of a profile's
            # backlog sweep, so keying one would enrol it in the automated runs.
            if existing is None:
                continue
            if existing == signatures[job_id]:
                continue
            conn.execute("UPDATE jobs SET dedupe_key = ? WHERE id = ?",
                         (signatures[job_id], job_id))
            stats["rekeyed"] += 1
    finally:
        conn.execute("CREATE UNIQUE INDEX IF NOT EXISTS idx_jobs_dedupe ON jobs(dedupe_key)")
        conn.commit()

    log.info("merged duplicate jobs: %s", stats)
    return stats
