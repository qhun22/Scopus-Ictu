"""Evaluation methodology regressions; synthetic facts only, no database needed."""

import json
from copy import deepcopy

import pytest

from scripts import evaluate_candidates
from scripts.candidate_evaluation import (
    HISTORY_COLUMNS,
    adjudicated_metrics,
    evaluate_tables,
    historical_automatic_candidates,
    ratio,
    reference_metrics,
    resolve_reference,
)

SID = "99999000101"
OTHER = "99999000102"


def world():
    tables = {key: [] for key in HISTORY_COLUMNS}
    tables["lecturers"] = [{"id": "l1", "email": "one@example.invalid", "is_active": True}]
    tables["scopus_authors"] = [{"id": "a1", "scopus_id": SID}]
    tables["publications"] = [{"id": "p1"}]
    tables["publication_authors"] = [{"id": "pa1", "scopus_author_id": "a1"}]
    return tables


def observation(
    tables,
    *,
    root="c1",
    lecturer="l1",
    author="a1",
    kind="NAME",
    rule="RULE_N2_HYPHEN",
    status="COMPLETED",
    time="2026-01-01T00:00:00Z",
):
    number = len(tables["candidate_generation_runs"]) + 1
    run_id, obs_id = f"r{number}", f"o{number}"
    if not any(row["id"] == root for row in tables["lecturer_scopus_candidates"]):
        tables["lecturer_scopus_candidates"].append(
            {"id": root, "lecturer_id": lecturer, "scopus_author_id": author, "status": "ACCEPTED"}
        )
    tables["candidate_generation_runs"].append(
        {
            "id": run_id,
            "rule_set_id": "M2.7A_CANDIDATE_EVIDENCE",
            "status": status,
            "completed_at": time,
            "created_at": time,
        }
    )
    tables["lecturer_scopus_candidate_observations"].append(
        {"id": obs_id, "candidate_id": root, "generation_run_id": run_id}
    )
    tables["lecturer_scopus_candidate_evidence"].append(
        {"id": f"e{number}", "observation_id": obs_id, "evidence_kind": kind, "rule_id": rule}
    )


def reference(*ids, email="one@example.invalid"):
    return {"entries": [{"email": email, "scopus_ids": list(ids)}]}


def test_missing_email_profiles_are_counted_as_rows_not_one_dictionary_key():
    t = world()
    t["lecturers"] += [
        {"id": "l2", "email": None, "is_active": True},
        {"id": "l3", "email": None, "is_active": False},
    ]
    result = evaluate_tables(t, reference(SID))
    assert result["data_snapshot"]["lecturers"] == 3
    assert result["reference_quality"]["lecturer_rows_without_email"] == 2


def test_duplicate_email_profiles_are_ambiguous_even_when_only_one_is_active():
    people = [
        {"id": "a", "email": " SAME@example.invalid ", "is_active": True},
        {"id": "b", "email": "same@example.invalid", "is_active": False},
    ]
    quality, pairs = resolve_reference(reference(SID, email="same@example.invalid"), people)
    assert pairs == set() and quality["ambiguous_lecturer_email_keys"] == 1
    assert quality["resolved_lecturers"] == 0


def test_identical_reference_entries_deduplicate_but_conflicting_entries_do_not_choose_last():
    r = reference(SID)
    r["entries"].append(deepcopy(r["entries"][0]))
    q, pairs = resolve_reference(r, world()["lecturers"])
    assert len(pairs) == 1 and q["duplicate_reference_email_keys"] == 1
    r["entries"][1]["scopus_ids"] = [OTHER]
    q, pairs = resolve_reference(r, world()["lecturers"])
    assert pairs == set() and q["conflicting_reference_id_sets"] == 1


def test_invalid_ids_missing_keys_and_repeated_ids_are_visible():
    r = reference(SID, SID, "bad", "", None)
    r["entries"].append({"email": "", "scopus_ids": [SID]})
    q, pairs = resolve_reference(r, world()["lecturers"])
    assert pairs == {("l1", SID)}
    assert q["invalid_author_id_values"] == 3
    assert q["duplicate_ids_within_entries"] == q["entries_without_email"] == 1


def test_ratio_is_unrounded_and_empty_denominator_is_null():
    assert ratio(2, 3) == 2 / 3 and ratio(2, 3) != 0.667
    assert ratio(0, 0) is None


def test_outside_reference_is_unknown_and_legacy_precision_is_only_agreement():
    t = world()
    t["scopus_authors"].append({"id": "a2", "scopus_id": OTHER})
    rows = [{"lecturer_id": "l1", "scopus_id": sid, "fit_level": "HIGH"} for sid in (SID, OTHER)]
    result = reference_metrics(
        t["lecturers"], t["scopus_authors"], rows, reference(SID), {SID, OTHER}
    )
    assert result["outside_reference_unknown"] == 1
    assert result["reference_agreement_rate"] == result["precision"] == 0.5
    assert "NOT true precision" in result["precision_interpretation"]
    assert "false_positive" not in result


def test_author_rows_and_publication_backed_scope_have_distinct_denominators():
    t = world()
    t["scopus_authors"].append({"id": "a2", "scopus_id": OTHER})
    observation(t)
    result = evaluate_tables(t, reference(SID, OTHER))
    assert result["coverage"] == 1 and result["publication_data_coverage"] == 0.5
    assert result["reference_pairs_without_imported_publications"] == 1
    assert result["recall_over_present_ids"] == 0.5
    assert result["scopes"]["all_resolved_publication_backed"]["recall_on_eligible_reference"] == 1


@pytest.mark.parametrize("state", ["PENDING", "ACCEPTED", "REJECTED", "SUPERSEDED"])
def test_all_review_states_are_generation_facts_not_truth_labels(state):
    t = world()
    observation(t)
    t["lecturer_scopus_candidates"][0]["status"] = state
    result = evaluate_tables(t, reference(SID))
    assert result["reference_pairs_proposed"] == 1


def test_inactive_historical_candidate_is_not_silently_dropped_by_ui_queue_policy():
    t = world()
    observation(t)
    t["lecturers"][0]["is_active"] = False
    result = evaluate_tables(t, reference(SID))
    assert result["reference_pairs_proposed"] == 1
    assert result["scopes"]["all_resolved_canonical"]["found_reference_pairs"] == 1
    assert result["scopes"]["active_resolved_canonical"]["eligible_reference_pairs"] == 0
    assert result["scopes"]["active_resolved_canonical"]["recall_on_eligible_reference"] is None


@pytest.mark.parametrize(
    "kind,rule,status",
    [
        ("NAME", "RULE_MANUAL_ADMIN", "COMPLETED"),
        ("SOURCE_CLAIM", "RULE_N2_HYPHEN", "COMPLETED"),
        ("NAME", "UNKNOWN_RULE", "COMPLETED"),
        ("NAME", "RULE_N2_HYPHEN", "FAILED"),
        ("NAME", "RULE_N2_HYPHEN", "RUNNING"),
    ],
)
def test_manual_source_unknown_and_incomplete_observations_are_not_automatic(kind, rule, status):
    t = world()
    observation(t, kind=kind, rule=rule, status=status)
    assert historical_automatic_candidates(t)[0] == []


def test_mixed_observations_count_pair_once_and_fit_context_is_explicit():
    t = world()
    observation(t)
    observation(t, rule="RULE_N2_FORMAT", time="2026-01-02T00:00:00Z")
    observation(t, rule="RULE_MANUAL_ADMIN", time="2026-01-03T00:00:00Z")
    rows, counts = historical_automatic_candidates(t)
    assert len(rows) == counts["automatic_name_roots"] == 1
    assert rows[0]["rules"] == ["RULE_N2_FORMAT", "RULE_N2_HYPHEN"]
    assert rows[0]["fit_observation_id"] == "o3"
    assert not rows[0]["fit_observation_is_automatic"]
    assert rows[0]["manual_observation_also_present"]
    assert len(rows[0]["automatic_observation_ids"]) == 2


def test_completed_publication_only_is_reported_separately_from_name_and_manual_sources():
    t = world()
    observation(t, kind="PUBLICATION", rule="RULE_KNOWN_PUBLICATION_DOI_EXACT")
    observation(t, rule="RULE_MANUAL_ADMIN", time="2026-01-03T00:00:00Z")
    result = evaluate_tables(t, reference(SID))
    assert result["reference_pairs_proposed"] == 0
    combined = result["historical_combined_automatic"]
    assert combined["reference_pairs_proposed"] == 1
    assert combined["provenance"]["automatic_publication_only_roots"] == 1
    rows, _ = historical_automatic_candidates(t, include_publication_only=True)
    assert rows[0]["rules"] == []
    assert rows[0]["has_completed_publication_only_observation"]


@pytest.mark.parametrize("contamination", ["SOURCE_CLAIM", "NAME"])
def test_publication_support_in_manual_or_claim_observation_does_not_manufacture_auto_origin(
    contamination,
):
    t = world()
    observation(t, kind="PUBLICATION", rule="RULE_KNOWN_PUBLICATION_DOI_EXACT")
    t["lecturer_scopus_candidate_evidence"].append(
        {
            "id": "extra",
            "observation_id": "o1",
            "evidence_kind": contamination,
            "rule_id": "RULE_MANUAL_ADMIN",
        }
    )
    assert historical_automatic_candidates(t, include_publication_only=True)[0] == []


def test_confusion_counts_exclude_unresolved_and_unknown_predictions_and_include_missed_positive():
    labels = [
        {"lecturer_id": "l", "scopus_id": str(i), "label": label}
        for i, label in enumerate(["MATCH", "NON_MATCH", "UNRESOLVED", "MATCH"])
    ]
    result = adjudicated_metrics({("l", str(i)) for i in [0, 1, 2, 9]}, labels)
    assert (result["TP"], result["FP_on_resolved_NON_MATCH"], result["FN"]) == (1, 1, 1)
    assert result["UNRESOLVED_predictions"] == result["unlabeled_predictions"] == 1
    assert result["precision_on_resolved_sample"] == result["recall_on_labeled_positives"] == 0.5
    assert result["F1_on_resolved_sample"] == 0.5 and not result["population_inference"]


def test_positive_only_corroboration_does_not_claim_precision_or_f1():
    result = adjudicated_metrics(
        {("l", SID)}, [{"lecturer_id": "l", "scopus_id": SID, "label": "MATCH"}]
    )
    assert result["TP"] == 1 and result["recall_on_labeled_positives"] == 1
    assert result["precision_on_resolved_sample"] is result["F1_on_resolved_sample"] is None
    with pytest.raises(ValueError, match="Conflicting"):
        adjudicated_metrics(
            set(),
            [
                {"lecturer_id": "l", "scopus_id": SID, "label": label}
                for label in ["MATCH", "NON_MATCH"]
            ],
        )


def test_offline_cli_never_opens_db_and_render_uses_reference_agreement(tmp_path, monkeypatch):
    def forbidden():
        raise AssertionError("Offline evaluation must never connect to DB")

    monkeypatch.setattr(evaluate_candidates, "_engine", forbidden)
    t = world()
    observation(t)
    source, ref = tmp_path / "snapshot.json", tmp_path / "ref.json"
    source.write_text(json.dumps({"tables": t}), encoding="utf-8")
    ref.write_text(json.dumps(reference(SID)), encoding="utf-8")
    output = tmp_path / "reports"
    assert (
        evaluate_candidates.main(
            ["--snapshot", str(source), "--reference", str(ref), "--out", str(output)]
        )
        == 0
    )
    result = json.loads(next(output.glob("*.json")).read_text(encoding="utf-8"))
    assert result["snapshot_sha256"] and result["reference_sha256"]
    rendered = next(output.glob("*.md")).read_text(encoding="utf-8")
    assert "KHÔNG phải true precision" in rendered
    assert "Độ chính xác theo mức phù hợp" not in rendered
