"""Pure evaluation of frozen candidate facts; never generates or verifies identities."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import UTC, datetime

from app.services.candidate_fit import assess_fit, is_ictu_affiliation
from app.services.matching.candidate_generator import RULE_ORDER

FIT_ORDER = ("HIGH", "MEDIUM", "LOW", "INSUFFICIENT")
HISTORY_COLUMNS = {
    "lecturers": "id email is_active",
    "scopus_authors": "id scopus_id",
    "publications": "id",
    "publication_authors": "id scopus_author_id",
    "lecturer_scopus_candidates": "id lecturer_id scopus_author_id status",
    "candidate_generation_runs": "id rule_set_id status completed_at created_at",
    "lecturer_scopus_candidate_observations": "id candidate_id generation_run_id",
    "lecturer_scopus_candidate_evidence": "id observation_id evidence_kind rule_id",
    "publication_author_affiliation_resolutions": "id publication_author_id",
    "publication_author_affiliations": "resolution_id raw_affiliation_text",
    "publication_author_affiliation_overrides": "publication_author_id affiliation_text status",
}


def ratio(numerator: int, denominator: int) -> float | None:
    """Retain full precision; formatting is the only place to round."""
    return numerator / denominator if denominator else None


def _email(value: object) -> str:
    return str(value or "").strip().casefold()


def resolve_reference(reference: dict, lecturers: list[dict]) -> tuple[dict, set[tuple[str, str]]]:
    """Resolve only unambiguous e-mail keys, with visible reference/identity defects."""
    profiles: dict[str, set[str]] = defaultdict(set)
    for row in lecturers:
        if key := _email(row.get("email")):
            profiles[key].add(str(row["id"]))
    groups: dict[str, list[set[str]]] = defaultdict(list)
    invalid_ids, missing_keys, duplicate_ids, valid_declared_pairs = 0, 0, 0, 0
    for entry in reference.get("entries", []):
        key = _email(entry.get("email"))
        if not key:
            missing_keys += 1
            continue
        ids = [str(value).strip() for value in entry.get("scopus_ids", [])]
        valid = [value for value in ids if re.fullmatch(r"\d{8,12}", value)]
        invalid_ids += len(ids) - len(valid)
        duplicate_ids += len(valid) - len(set(valid))
        valid_declared_pairs += len(set(valid))
        groups[key].append(set(valid))
    pairs, resolved_ids = set(), set()
    ambiguous, absent, contradictory = 0, 0, 0
    for key, assertions in groups.items():
        if any(ids != assertions[0] for ids in assertions[1:]):
            contradictory += 1
            continue
        if len(profiles[key]) > 1:
            ambiguous += 1
        elif not profiles[key]:
            absent += 1
        else:
            lecturer_id = next(iter(profiles[key]))
            resolved_ids.add(lecturer_id)
            pairs.update((lecturer_id, sid) for sid in assertions[0])
    quality = {
        "raw_reference_entries": len(reference.get("entries", [])),
        "unique_nonempty_email_keys": len(groups),
        "entries_without_email": missing_keys,
        "invalid_author_id_values": invalid_ids,
        "duplicate_ids_within_entries": duplicate_ids,
        "valid_declared_pairs_before_entry_deduplication": valid_declared_pairs,
        "duplicate_reference_email_keys": sum(len(items) > 1 for items in groups.values()),
        "conflicting_reference_id_sets": contradictory,
        "ambiguous_lecturer_email_keys": ambiguous,
        "unresolved_lecturer_email_keys": absent,
        "resolved_lecturers": len(resolved_ids),
        "resolved_reference_pairs": len(pairs),
        "lecturer_rows_without_email": sum(not _email(r.get("email")) for r in lecturers),
        "duplicated_nonempty_lecturer_email_keys": sum(len(ids) > 1 for ids in profiles.values()),
    }
    return quality, pairs


def affiliation_position_counts(tables: dict) -> dict[str, int]:
    """Use the production ICTU predicate and the same position deduplication."""
    positions = {
        str(r["id"]): str(r["scopus_author_id"]) for r in tables.get("publication_authors", [])
    }
    resolutions = {
        str(r["id"]): str(r["publication_author_id"])
        for r in tables.get("publication_author_affiliation_resolutions", [])
    }
    found: dict[str, set[str]] = defaultdict(set)
    for row in tables.get("publication_author_affiliations", []):
        position = resolutions.get(str(row["resolution_id"]))
        if position in positions and is_ictu_affiliation(row.get("raw_affiliation_text")):
            found[positions[position]].add(position)
    for row in tables.get("publication_author_affiliation_overrides", []):
        position = str(row["publication_author_id"])
        if (
            row.get("status") == "ACTIVE"
            and position in positions
            and is_ictu_affiliation(row.get("affiliation_text"))
        ):
            found[positions[position]].add(position)
    return {key: len(value) for key, value in found.items()}


def _time(value: object) -> datetime:
    if value is None:
        return datetime.min.replace(tzinfo=UTC)
    parsed = value if isinstance(value, datetime) else datetime.fromisoformat(str(value))
    return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed.astimezone(UTC)


def historical_automatic_candidates(
    tables: dict, *, include_publication_only: bool = False
) -> tuple[list[dict], dict]:
    """Attribution requires a real automatic NAME observation in a completed run.

    Fit uses the current completed observation (as the production UI does); the
    attribution and assessment observations are explicitly kept separate.
    """
    lecturers = {str(r["id"]): r for r in tables["lecturers"]}
    authors = {str(r["id"]): str(r["scopus_id"]) for r in tables["scopus_authors"]}
    runs = {str(r["id"]): r for r in tables["candidate_generation_runs"]}
    observations: dict[str, list[dict]] = defaultdict(list)
    evidence: dict[str, list[dict]] = defaultdict(list)
    for row in tables["lecturer_scopus_candidate_observations"]:
        if runs.get(str(row["generation_run_id"]), {}).get("status") == "COMPLETED":
            observations[str(row["candidate_id"])].append(row)
    for row in tables["lecturer_scopus_candidate_evidence"]:
        evidence[str(row["observation_id"])].append(row)
    roots = tables["lecturer_scopus_candidates"]
    active_roots = [r for r in roots if lecturers[str(r["lecturer_id"])].get("is_active", True)]
    ambiguity = Counter(str(r["lecturer_id"]) for r in active_roots)
    sharing = Counter(str(r["scopus_author_id"]) for r in active_roots)
    affiliated = affiliation_position_counts(tables)
    rows, categories = [], Counter()
    for root in roots:
        completed = observations[str(root["id"])]
        automatic = [
            o
            for o in completed
            if any(
                e["evidence_kind"] == "NAME" and e["rule_id"] in RULE_ORDER
                for e in evidence[str(o["id"])]
            )
        ]
        publication_only = [
            o
            for o in completed
            if runs[str(o["generation_run_id"])].get("rule_set_id") == "M2.7A_CANDIDATE_EVIDENCE"
            and evidence[str(o["id"])]
            and all(
                e["evidence_kind"] == "PUBLICATION"
                and e["rule_id"]
                in {"RULE_KNOWN_PUBLICATION_DOI_EXACT", "RULE_KNOWN_PUBLICATION_TITLE_EXACT"}
                for e in evidence[str(o["id"])]
            )
        ]
        has_name_generation = bool(automatic)
        categories["automatic_publication_only_roots"] += int(bool(publication_only))
        if include_publication_only:
            automatic += publication_only
        if not automatic:
            categories["roots_excluded_from_this_generation_scope"] += 1
            continue
        latest = max(
            completed,
            key=lambda o: (
                _time(runs[str(o["generation_run_id"])].get("completed_at")),
                _time(runs[str(o["generation_run_id"])].get("created_at")),
                str(o["generation_run_id"]),
            ),
        )
        current_evidence = evidence[str(latest["id"])]
        author_id, lecturer_id = str(root["scopus_author_id"]), str(root["lecturer_id"])
        rules = sorted(
            {
                e["rule_id"]
                for o in automatic
                for e in evidence[str(o["id"])]
                if e["evidence_kind"] == "NAME" and e["rule_id"] in RULE_ORDER
            }
        )
        has_manual = any(
            e["rule_id"] == "RULE_MANUAL_ADMIN" for o in completed for e in evidence[str(o["id"])]
        )
        has_claim = any(
            e["evidence_kind"] == "SOURCE_CLAIM" for o in completed for e in evidence[str(o["id"])]
        )
        assessment = assess_fit(
            name_evidence_count=sum(e["evidence_kind"] == "NAME" for e in current_evidence),
            publication_support_count=sum(
                e["evidence_kind"] == "PUBLICATION" for e in current_evidence
            ),
            ictu_affiliation_papers=affiliated.get(author_id, 0),
            is_shared_author=sharing[author_id] > 1,
            is_ambiguous_lecturer=ambiguity[lecturer_id] > 1,
        )
        rows.append(
            {
                "candidate_id": str(root["id"]),
                "lecturer_id": lecturer_id,
                "scopus_id": authors[author_id],
                "status": root["status"],
                "fit_level": assessment.level,
                "fit_reasons": list(assessment.reasons),
                "rules": rules,
                "automatic_observation_ids": sorted(str(o["id"]) for o in automatic),
                "fit_observation_id": str(latest["id"]),
                "fit_observation_is_automatic": latest in automatic,
                "manual_observation_also_present": has_manual,
                "source_claim_observation_also_present": has_claim,
                "is_active": lecturers[lecturer_id].get("is_active", True),
                "has_automatic_name_observation": has_name_generation,
                "has_completed_publication_only_observation": bool(publication_only),
            }
        )
        categories["mixed_auto_and_manual_roots"] += int(has_manual)
        categories["mixed_auto_and_source_claim_roots"] += int(has_claim)
    categories["automatic_name_roots"] = sum(r["has_automatic_name_observation"] for r in rows)
    categories["included_generation_roots"] = len(rows)
    categories["all_roots"] = len(roots)
    return rows, dict(categories)


def reference_metrics(
    lecturers: list[dict],
    authors: list[dict],
    candidates: list[dict],
    reference: dict,
    publication_backed_ids: set[str],
) -> dict:
    quality, reference_pairs = resolve_reference(reference, lecturers)
    lecturer_map = {str(r["id"]): r for r in lecturers}
    known_ids = {str(r["scopus_id"]) for r in authors}
    by_pair = {(str(r["lecturer_id"]), str(r["scopus_id"])): r for r in candidates}
    proposed = set(by_pair)
    reference_lecturers = {lid for lid, _ in reference_pairs}
    scoped_proposals = {p for p in proposed if p[0] in reference_lecturers}
    confirmed = scoped_proposals & reference_pairs
    present = {p for p in reference_pairs if p[1] in known_ids}
    backed = {p for p in reference_pairs if p[1] in publication_backed_ids}
    scopes = {}
    for name, active_only, backed_only in [
        ("all_resolved_canonical", False, False),
        ("all_resolved_publication_backed", False, True),
        ("active_resolved_canonical", True, False),
        ("active_resolved_publication_backed", True, True),
    ]:
        eligible = {
            p
            for p in (backed if backed_only else present)
            if not active_only or lecturer_map[p[0]].get("is_active", True)
        }
        cohort = {
            p
            for p in reference_pairs
            if not active_only or lecturer_map[p[0]].get("is_active", True)
        }
        people = {lid for lid, _ in cohort}
        predictions = {
            p
            for p in proposed
            if p[0] in people and (not backed_only or p[1] in publication_backed_ids)
        }
        found = predictions & eligible
        scopes[name] = {
            "reference_pairs_in_cohort": len(cohort),
            "eligible_reference_pairs": len(eligible),
            "found_reference_pairs": len(found),
            "reference_data_coverage": ratio(len(eligible), len(cohort)),
            "recall_on_eligible_reference": ratio(len(found), len(eligible)),
            "proposed_pairs": len(predictions),
            "reference_agreement_rate": ratio(len(predictions & reference_pairs), len(predictions)),
            "outside_reference_unknown": len(predictions - reference_pairs),
            "missing_reference_pairs": [list(p) for p in sorted(eligible - predictions)],
        }
    by_fit = {}
    for fit in FIT_ORDER:
        selected = {p for p in scoped_proposals if by_pair[p].get("fit_level") == fit}
        matched = selected & reference_pairs
        agreement = ratio(len(matched), len(selected))
        by_fit[fit] = {
            "proposed": len(selected),
            "confirmed": len(matched),
            "outside_reference_unknown": len(selected - reference_pairs),
            "reference_agreement_rate": agreement,
            "precision": agreement,
        }
    agreement = ratio(len(confirmed), len(scoped_proposals))
    return {
        "methodology_version": "reference-evaluation/2",
        "reference_quality": quality,
        "data_snapshot": {
            "lecturers": len(lecturers),
            "scopus_authors": len(known_ids),
            "active_lecturers": sum(r.get("is_active", True) for r in lecturers),
            "publication_backed_author_ids": len(publication_backed_ids),
        },
        "reference_lecturers": quality["unique_nonempty_email_keys"],
        "lecturers_in_both": quality["resolved_lecturers"],
        "reference_pairs": len(reference_pairs),
        "reference_pairs_present_in_scopus_data": len(present),
        "reference_pairs_with_imported_publications": len(backed),
        "reference_pairs_without_imported_publications": len(present - backed),
        "coverage": ratio(len(present), len(reference_pairs)),
        "publication_data_coverage": ratio(len(backed), len(reference_pairs)),
        "proposed_pairs_for_these_lecturers": len(scoped_proposals),
        "confirmed_by_reference": len(confirmed),
        "precision": agreement,
        "precision_interpretation": "Deprecated alias: reference agreement, NOT true precision",
        "reference_agreement_rate": agreement,
        "reference_pairs_proposed": len(confirmed),
        "recall_over_present_ids": ratio(len(confirmed & present), len(present)),
        "outside_reference_unknown": len(scoped_proposals - reference_pairs),
        "by_fit": by_fit,
        "scopes": scopes,
        "missing_reference_pairs": [list(p) for p in sorted(reference_pairs - proposed)],
    }


def evaluate_tables(tables: dict, reference: dict) -> dict:
    candidates, provenance = historical_automatic_candidates(tables)
    authors = {str(r["id"]): str(r["scopus_id"]) for r in tables["scopus_authors"]}
    backed = {authors[str(r["scopus_author_id"])] for r in tables["publication_authors"]}
    result = reference_metrics(
        tables["lecturers"], tables["scopus_authors"], candidates, reference, backed
    )
    result["data_snapshot"]["publications"] = len(tables["publications"])
    result["automatic_provenance"] = provenance
    combined, combined_provenance = historical_automatic_candidates(
        tables, include_publication_only=True
    )
    result["historical_combined_automatic"] = reference_metrics(
        tables["lecturers"], tables["scopus_authors"], combined, reference, backed
    )
    result["historical_combined_automatic"]["provenance"] = combined_provenance
    result["historical_combined_automatic"]["publication_only_provenance_note"] = (
        "Completed canonical generation run, only recognized PUBLICATION evidence; "
        "automatic origin inferred from persistence contract, discovery-stage marker not stored"
    )
    result["measurement_scope"] = "Historical completed automatic NAME rules; all review states"
    return result


def adjudicated_metrics(predicted: set[tuple[str, str]], labels: list[dict]) -> dict:
    """Counts on an explicit label cohort; unknown predictions are never false positives.

    Positive-only source corroboration supports recall on that positive cohort,
    but cannot establish precision/F1. No population inference is implied.
    """
    resolved = {}
    for row in labels:
        key = (str(row["lecturer_id"]), str(row["scopus_id"]))
        label = row["label"]
        if label not in {"MATCH", "NON_MATCH", "UNRESOLVED"}:
            raise ValueError("Unknown evaluation label")
        if key in resolved and resolved[key] != label:
            raise ValueError("Conflicting evaluation labels for the same pair")
        resolved[key] = label
    positives = {key for key, value in resolved.items() if value == "MATCH"}
    negatives = {key for key, value in resolved.items() if value == "NON_MATCH"}
    pending = {key for key, value in resolved.items() if value == "UNRESOLVED"}
    tp, fp, fn = len(predicted & positives), len(predicted & negatives), len(positives - predicted)
    precision = ratio(tp, tp + fp) if negatives else None
    recall = ratio(tp, tp + fn)
    return {
        "TP": tp,
        "FP_on_resolved_NON_MATCH": fp,
        "FN": fn,
        "MATCH_labels": len(positives),
        "NON_MATCH_labels": len(negatives),
        "UNRESOLVED_labels": len(pending),
        "UNRESOLVED_predictions": len(predicted & pending),
        "unlabeled_predictions": len(predicted - resolved.keys()),
        "precision_on_resolved_sample": precision,
        "recall_on_labeled_positives": recall,
        "F1_on_resolved_sample": ratio(2 * tp, 2 * tp + fp + fn)
        if precision is not None and recall is not None
        else None,
        "precision_limitation": None if negatives else "No independently adjudicated negatives",
        "population_inference": False,
    }
