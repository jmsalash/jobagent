from jobagent.core.insights import cluster_notes


def rows(*items):
    return [{"application_id": a, "company": c, "title": "t", "critic": "recruiter",
             "passed": False, "note": n} for a, c, n in items]


def test_clusters_only_patterns_seen_in_two_or_more_applications():
    out = cluster_notes(rows(
        (1, "A", "The top third of the CV is BI heavy for an AI ad"),
        (2, "B", "Recruiter scanning the top third finds Power BI first"),
        (3, "C", "letter could be warmer"),
    ))
    assert len(out) == 1
    assert out[0]["count"] == 2 and out[0]["applications"] == [1, 2]
    assert "top third" in out[0]["label"].lower()


def test_same_application_twice_is_not_a_pattern():
    out = cluster_notes(rows(
        (1, "A", "top third is wrong"),
        (1, "A", "top third again, same pack"),
    ))
    assert out == []


def test_examples_capped_and_sorted_by_count():
    out = cluster_notes(rows(
        (1, "A", "top third is wrong"), (2, "B", "top third is wrong"),
        (3, "C", "top third is wrong"), (4, "D", "top third is wrong"),
        (5, "E", "Transformer vocabulary is missing from the CV"),
        (6, "F", "vocabulary the ad uses is missing"),
    ))
    assert out[0]["count"] == 4 and len(out[0]["examples"]) == 3
    assert out[1]["count"] == 2


def test_overreach_note_is_not_clustered_as_vocabulary():
    # Bug: an authenticity-critic overreach note like
    # "overreach: 'led the vocabulary overhaul': the ad's vocabulary gap is not proof
    # of this claim" contains the substring "vocabulary" and got filed under the
    # vocabulary-gap label by naive substring matching. Overreach notes are per-pack
    # claim problems, not recurring master-CV patterns, and must never cluster.
    out = cluster_notes(rows(
        (1, "A", "overreach: 'led the vocabulary overhaul': not supported by the CV"),
        (2, "B", "overreach: 'vocabulary transformation lead': not supported by the CV"),
    ))
    assert out == []


def test_note_saying_no_master_cv_change_needed_does_not_cluster_as_master_cv():
    # Bug: MASTER_HINTS matched the bare substring "master cv" with no polarity check,
    # so a note saying the fact is fixable by tailoring and does NOT need a master CV
    # change was filed under "Needs a change to the master CV" anyway.
    out = cluster_notes(rows(
        (1, "A", "fixable by tailoring, no master CV change needed"),
        (2, "B", "fixable by tailoring, no master CV change needed"),
    ))
    assert out == []


def test_specific_vocabulary_note_files_under_vocabulary_not_generic_master_cv():
    # Bug: "master cv" was checked before the more specific "vocabulary" pattern, so a
    # note naming a specific gap filed under the generic label instead.
    out = cluster_notes(rows(
        (1, "A", "Transformer vocabulary is missing; this needs a change to the master CV"),
        (2, "B", "LLM vocabulary is missing; this needs a change to the master CV"),
    ))
    assert len(out) == 1
    assert out[0]["label"] == "Vocabulary these ads expect is missing from the CV"


def test_pass_note_on_weak_fit_pack_does_not_surface_as_a_vocabulary_gap():
    # Bug: a PASS note explaining a weak fit ("the ad's vocabulary is absent, but his
    # experience does not support it") could surface as "Vocabulary these ads expect
    # is missing from the CV", and following that would put an unsupported claim on
    # the CV -- a Global Constraint violation. Must never cluster, whether caught by
    # the passed flag or by the "does not support" text itself.
    rows_ = [
        {"application_id": 1, "company": "A", "title": "t", "critic": "recruiter",
         "passed": True, "note": "the ad's vocabulary is absent, but his experience "
                                  "does not support it"},
        {"application_id": 2, "company": "B", "title": "t", "critic": "recruiter",
         "passed": True, "note": "the ad's vocabulary is absent, but his experience "
                                  "does not support it"},
    ]
    assert cluster_notes(rows_) == []


def test_examples_prefer_distinct_applications_before_repeating_one():
    # application 1 contributes three notes for the same pattern; applications
    # 2 and 3 contribute one each. With only 3 example slots, a pattern that is
    # supposedly recurring across packs must not show three examples all from
    # application 1: distinct applications get priority.
    out = cluster_notes(rows(
        (1, "A", "top third is wrong, first mention"),
        (1, "A", "top third is wrong, second mention"),
        (1, "A", "top third is wrong, third mention"),
        (2, "B", "top third is wrong too"),
        (3, "C", "top third is wrong here as well"),
    ))
    assert len(out) == 1
    example_apps = []
    notes_by_app = {
        "top third is wrong, first mention": 1, "top third is wrong, second mention": 1,
        "top third is wrong, third mention": 1, "top third is wrong too": 2,
        "top third is wrong here as well": 3,
    }
    for e in out[0]["examples"]:
        example_apps.append(notes_by_app[e])
    assert set(example_apps) == {1, 2, 3}
