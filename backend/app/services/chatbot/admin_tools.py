"""Read-only projections for chatbot questions about administration and evidence."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.exceptions import APIError
from app.models.candidate import (
    CandidateGenerationRun,
    LecturerScopusCandidate,
    LecturerScopusCandidateObservation,
)
from app.models.feedback import FeedbackReport
from app.models.governance import AuditEvent, User
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer, LecturerKnownPublication, LecturerSourceSnapshot
from app.models.publication import (
    Publication,
    PublicationAuthor,
    ScopusAuthor,
    ScopusAuthorNameVariant,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.schemas.publication_api import PublicationDetailResponse
from app.schemas.scopus_import import ScopusImportResponse
from app.services import affiliation_enrichment_service, affiliation_workflow
from app.services.candidate_fit import ictu_affiliation_positions
from app.services.dashboard_queries import get_dashboard_charts
from app.services.lecturer_dataset import craw_ingestion_workflow
from app.services.matching.candidate_persistence import (
    GENERATION_RULE_SET_ID,
    GENERATION_RULE_SET_VERSION,
)
from app.services.publication_queries import get_publication_detail
from app.services.scopus_import_service import get_import, list_imports
from app.services.text_folding import fold_text


def _ictu_affiliation_papers(db: Session, author_id: UUID) -> list[dict[str, Any]]:
    positions = ictu_affiliation_positions(db, [author_id]).get(author_id)
    if not positions:
        return []
    rows = db.execute(
        select(Publication.title, Publication.doi, Publication.eid, PublicationAuthor.author_order)
        .join(PublicationAuthor, PublicationAuthor.publication_id == Publication.id)
        .where(PublicationAuthor.id.in_(positions))
        .order_by(
            Publication.year.desc().nullslast(), Publication.eid, PublicationAuthor.author_order,
        )
        .limit(5)
    )
    return [
        {"title": title, "doi": doi, "eid": eid, "position": order, "path": f"/publications/{eid}"}
        for title, doi, eid, order in rows
    ]


def review_evidence(db: Session, user: User | None, candidate_id: UUID) -> dict[str, Any]:
    # Reuse the review UI's evidence, including provenance for older observations.
    from app.api.v1.endpoints.reviews import review_candidate_detail

    try:
        detail = review_candidate_detail(candidate_id, user, db)
    except APIError as exc:
        return {"candidate_found": False, "code": exc.code, "path": "/reviews"}

    approved_ids = set(db.scalars(
        select(ScopusAuthor.scopus_id)
        .join(LecturerScopusIdentity, LecturerScopusIdentity.scopus_author_id == ScopusAuthor.id)
        .where(
            LecturerScopusIdentity.lecturer_id == detail.lecturer.id,
            LecturerScopusIdentity.status == "APPROVED",
        )
    ))
    variant = ScopusAuthorNameVariant
    variant_sources = db.execute(
        select(variant.variant_name, variant.variant_type, ScopusImport.file_name,
               RawScopusRecord.row_number)
        .join(RawScopusRecord, RawScopusRecord.id == variant.first_seen_raw_record_id)
        .join(ScopusImport, ScopusImport.id == RawScopusRecord.import_id)
        .where(variant.scopus_author_id == detail.scopus_author.id)
        .order_by(variant.variant_name, variant.variant_type).limit(20)
    )
    publications = []
    for evidence in detail.publication_evidence[:5]:
        pub = get_publication_detail(db, eid=evidence.eid) if evidence.eid else None
        authors = [
            {
                "name": author.preferred_name,
                "scopus_id": author.scopus_id,
                "position": author.author_order,
                "approved_ictu_lecturer": author.ictu_lecturer_name,
                "affiliation_status": author.affiliation_status,
            }
            for author in (pub.authors if pub else [])
        ]
        publications.append({
            "title": evidence.title,
            "doi": evidence.doi,
            "eid": evidence.eid,
            "match_basis": evidence.reconciliation,
            "rule": evidence.rule_id,
            "lecturer_publication_source": (
                evidence.lecturer_source.model_dump() if evidence.lecturer_source else None
            ),
            "candidate_author_position": evidence.scopus_author_order,
            "authors": authors[:20],
            "author_count": len(authors),
            "candidate_author_on_publication": next(
                (a for a in authors if a["scopus_id"] == detail.scopus_author.scopus_id), None,
            ),
            "other_positions_already_linked_to_this_lecturer": [
                a for a in authors
                if a["scopus_id"] != detail.scopus_author.scopus_id
                and a["scopus_id"] in approved_ids
            ][:10],
            "csv_sources": _csv_sources(pub) if pub else [],
            "path": f"/publications/{evidence.eid}" if evidence.eid else None,
        })
    return {
        "candidate_found": True,
        "status": detail.candidate_status,
        "lecturer_name": detail.lecturer.full_name,
        "ictu_profile_source": detail.lecturer.repository_profile_url,
        "scopus_author": detail.scopus_author.model_dump(exclude={"id", "name_variants"}),
        "name_variants": detail.scopus_author.name_variants[:20],
        "variant_first_csv_sources": [
            {"name": name, "kind": kind, "file_name": file_name, "row": row}
            for name, kind, file_name, row in variant_sources
        ],
        "name_evidence": [
            {
                "rule": item.rule_id,
                "version": item.rule_version,
                "lecturer_name": item.lecturer_source_value,
                "matched_scopus_name": item.scopus_surface_value,
                "name_kind": item.scopus_surface_type,
            }
            for item in detail.name_evidence[:12]
        ],
        "name_evidence_count": len(detail.name_evidence),
        "publication_evidence": publications,
        "publication_evidence_count": len(detail.publication_evidence),
        "ictu_affiliation_paper_count": detail.fit.ictu_affiliation_papers if detail.fit else 0,
        "ictu_affiliation_paper_sample": (
            _ictu_affiliation_papers(db, detail.scopus_author.id)
            if detail.fit and detail.fit.ictu_affiliation_papers else []
        ),
        "review_policy": detail.review_policy.model_dump(),
        "observation_at": detail.current_observation.observed_at.isoformat(),
        "observation_rule_version": detail.current_observation.generation_run_rule_set_version,
        "automatic_rule_version_available": GENERATION_RULE_SET_VERSION,
        "path": "/reviews",
    }


def _csv_sources(detail: PublicationDetailResponse) -> list[dict[str, Any]]:
    return [
        {"file_name": item.file_name, "row": item.row_number}
        for item in detail.provenance[:5]
    ]


def publication_context(detail: PublicationDetailResponse, scopus_id: str) -> dict[str, Any]:
    selected = [a for a in detail.authors if a.scopus_id == scopus_id]
    return {
        "path": f"/publications/{detail.eid}",
        "author_count": len(detail.authors),
        "affiliation_summary": (
            detail.affiliation_summary.model_dump() if detail.affiliation_summary else None
        ),
        "csv_sources": _csv_sources(detail),
        "author_positions": [
            {
                "position": author.author_order,
                "scopus_id": author.scopus_id,
                "affiliation_status": author.affiliation_status,
                "source_has_affiliation": author.source_has_affiliation,
                "affiliations": [
                    {
                        "source": item.source_system,
                        "status": item.link_status,
                        "unit": item.raw_affiliation_text,
                        "source_doi": item.provenance.source_doi,
                        "external_position": item.provenance.external_position,
                        "link_method": item.provenance.link_method,
                    }
                    for item in author.affiliations[:8]
                ],
                "source_resolutions": [
                    item.model_dump(mode="json", exclude={"source_work_id"})
                    for item in author.affiliation_resolutions[:8]
                ],
                "manual_affiliations": [
                    item.model_dump(mode="json", exclude={"reason"})
                    for item in author.affiliation_overrides[:5]
                ],
            }
            for author in selected[:10]
        ],
    }


def lecturer_context(db: Session, lecturer: Lecturer) -> dict[str, Any]:
    accounts = db.execute(select(User.role, User.is_active).where(User.lecturer_id == lecturer.id))
    snapshot = db.execute(
        select(
            LecturerSourceSnapshot.source_system, LecturerSourceSnapshot.source_url,
            LecturerSourceSnapshot.fetched_at, LecturerSourceSnapshot.validation_status,
        )
        .where(LecturerSourceSnapshot.lecturer_id == lecturer.id)
        .order_by(LecturerSourceSnapshot.fetched_at.desc(), LecturerSourceSnapshot.id.desc())
        .limit(1)
    ).first()
    latest_payload = db.scalar(
        select(LecturerSourceSnapshot.raw_payload)
        .where(LecturerSourceSnapshot.lecturer_id == lecturer.id)
        .order_by(LecturerSourceSnapshot.fetched_at.desc(), LecturerSourceSnapshot.id.desc())
        .limit(1)
    ) or {}
    prov = latest_payload.get("provenance") if isinstance(latest_payload, dict) else None
    prov = prov if isinstance(prov, dict) else {}
    known_count = db.scalar(
        select(func.count()).select_from(LecturerKnownPublication)
        .where(LecturerKnownPublication.lecturer_id == lecturer.id)
    )
    return {
        "linked_accounts": [{"role": role, "active": active} for role, active in accounts],
        "repository_profile_url": lecturer.repository_profile_url,
        "latest_saved_source": {
            "source_system": snapshot.source_system,
            "url": snapshot.source_url,
            "fetched_at": snapshot.fetched_at.isoformat(),
            "validation_status": snapshot.validation_status,
        } if snapshot else None,
        "known_publications_in_source": known_count,
        "profile_in_use": lecturer.is_active,
        "source_status": {
            "status_on_faculty_site": prov.get("site_status"),
            "removed_reason": prov.get("removed_reason"),
            "redirects_to": prov.get("redirects_to"),
            "removed_at": prov.get("removed_from_site_at"),
        } if any(prov.get(k) for k in ("site_status", "removed_reason")) else None,
    }


def _import_summary(item: ScopusImportResponse) -> dict[str, Any]:
    normalization = item.normalization_summary or {}
    authors = normalization.get("authors") or {}
    lecturer = item.lecturer_summary or {}
    fatal = (item.error_summary or {}).get("fatal_error") or {}
    duplicate = item.duplicate_of or {}
    return {
        "import_id": str(item.id),
        "file_name": item.file_name,
        "type": item.type,
        "status": item.status,
        "confirmed": item.confirmed if item.type == "SCOPUS" else None,
        "confirmed_at": item.confirmed_at.isoformat() if item.confirmed_at else None,
        "created_at": item.created_at.isoformat(),
        "updated_at": item.updated_at.isoformat(),
        "total_rows": item.total_records,
        "processed_rows": item.processed_records,
        "imported_rows": item.imported_records,
        "failed_rows": item.failed_records,
        "progress_percent": item.progress_percent,
        "row_error_sample": [
            {key: error[key] for key in ("row_number", "code") if key in error}
            for error in item.row_errors[:8]
        ],
        "fatal_error_code": fatal.get("code"),
        "lecturer_changes": {
            key: lecturer[key] for key in (
                "created", "updated", "unchanged", "conflicts", "warnings",
                "accounts_created", "accounts_skipped",
            ) if key in lecturer
        },
        "publication_normalization": (
            item.normalization.model_dump() if item.normalization else None
        ),
        "author_normalization": {
            key: authors[key] for key in (
                "status", "raw_records_processed", "raw_records_failed", "author_occurrences",
                "authors_created", "authors_existing", "variants_created", "conflicts",
            ) if key in authors and isinstance(authors[key], (int, str))
        },
        "author_position_discrepancy_count": len(authors.get("position_discrepancies") or []),
        "author_error_sample": [
            {key: error[key] for key in ("row_number", "code") if key in error}
            for error in (authors.get("errors") or [])[:8] if isinstance(error, dict)
        ],
        "archived": item.archived,
        "in_use": item.in_use,
        "usage": {key: item.usage.get(key, 0) for key in (
            "publication_source_links", "author_variant_links",
        )},
        "duplicate_of_file": duplicate.get("file_name"),
    }


def _imports(db: Session, record_id: UUID | None, file_name: str) -> dict[str, Any]:
    if record_id:
        item = get_import(db, record_id)
        return {"import": _import_summary(item) if item else None, "path": "/imports"}
    recent = list_imports(db, limit=30, include_archived=True)
    if file_name:
        matches = [item for item in recent if fold_text(file_name) in fold_text(item.file_name)]
        return {"matching_recent_imports": [_import_summary(item) for item in matches[:5]],
                "history_search_limit": 30, "path": "/imports"}
    visible = [item for item in recent if not item.archived]
    latest = {kind: next((item for item in visible if item.type == kind), None)
              for kind in ("SCOPUS", "LECTURERS")}
    return {
        "latest_visible_imports": {
            kind: _import_summary(item) if item else None for kind, item in latest.items()
        },
        "recent_imports": [_import_summary(item) for item in recent[:3]],
        "history_search_limit": 30,
        "path": "/imports",
    }


def _affiliations(db: Session, record_id: UUID | None) -> dict[str, Any]:
    job = (
        affiliation_enrichment_service.get_job(db, record_id) if record_id
        else affiliation_enrichment_service.get_latest_job(db)
    )
    coverage = get_dashboard_charts(db).affiliation_coverage
    applied = affiliation_workflow.database_summary(db)["last_run"]
    return {
        "requested_job_found": job is not None if record_id else None,
        "online_collection": {
            "job_id": str(job.id),
            "status": job.status,
            "processed_dois": job.processed_dois,
            "total_dois": job.total_dois,
            "openalex_found": job.openalex_found,
            "crossref_found": job.crossref_found,
            "orcid_fetched": job.orcid_fetched,
            "updated_at": job.updated_at.isoformat(),
            "error_code": (job.error_summary or {}).get("code"),
            "resumable": (
                job.status in {"FAILED", "CANCELLED"}
                and job.processed_dois < len(job.doi_list or [])
            ),
        } if job else None,
        "last_apply_event": {key: applied[key] for key in ("action", "at")} if applied else None,
        "positions_with_affiliation": coverage.positions_with_affiliation,
        "positions_without_affiliation": coverage.positions_without_affiliation,
        "path": "/normalization/affiliations",
    }


def _matching(db: Session) -> dict[str, Any]:
    run = db.scalar(
        select(CandidateGenerationRun).where(
            CandidateGenerationRun.rule_set_id == GENERATION_RULE_SET_ID,
            CandidateGenerationRun.status == "COMPLETED",
        ).order_by(CandidateGenerationRun.completed_at.desc(), CandidateGenerationRun.id.desc())
        .limit(1)
    )
    candidate = LecturerScopusCandidate
    observation = LecturerScopusCandidateObservation
    rows = db.execute(
        select(candidate.status, func.count(), func.count(observation.id))
        .outerjoin(observation, (observation.candidate_id == candidate.id)
                   & (observation.generation_run_id == (run.id if run else None)))
        .group_by(candidate.status)
    ).all()
    counts = {status: total for status, total, _ in rows}
    latest_counts = {status: observed for status, _, observed in rows if observed}
    craw_event = db.execute(
        select(AuditEvent.action, AuditEvent.created_at, AuditEvent.event_metadata)
        .where(AuditEvent.action.in_((craw_ingestion_workflow.APPLIED_ACTION,
                                     craw_ingestion_workflow.FAILED_ACTION)))
        .order_by(AuditEvent.created_at.desc()).limit(1)
    ).first()
    craw_result = ((craw_event.event_metadata or {}).get("result") or {}) if craw_event else {}
    return {
        "available_automatic_rule_version": GENERATION_RULE_SET_VERSION,
        "latest_completed_automatic_run": {
            "rule_version": run.rule_set_version,
            "completed_at": run.completed_at.isoformat() if run.completed_at else None,
            "observed_pairs_by_current_status": latest_counts,
            "pending_pairs_not_observed_in_this_run": counts.get("PENDING", 0)
            - latest_counts.get("PENDING", 0),
        } if run else None,
        "all_pairs_by_current_status": counts,
        "last_ictu_publication_import_event": {
            "action": craw_event.action,
            "at": craw_event.created_at.isoformat(),
            "counts": {key: value for key, value in craw_result.items() if type(value) is int},
        } if craw_event else None,
        "path": "/normalization/matching",
    }


def _audit(db: Session, record_id: UUID | None, action: str) -> dict[str, Any]:
    stmt = select(AuditEvent.action, AuditEvent.entity_type, AuditEvent.created_at)
    if record_id:
        stmt = stmt.where(AuditEvent.entity_id == record_id)
    if action:
        stmt = stmt.where(AuditEvent.action == action.upper())
    rows = db.execute(stmt.order_by(AuditEvent.created_at.desc()).limit(10)).all()
    return {
        "recent_events": [
            {"action": action, "entity_type": entity, "at": at.isoformat()}
            for action, entity, at in rows
        ],
        "path": "/audit-logs",
    }


def _feedback(db: Session, record_id: UUID | None) -> dict[str, Any]:
    if record_id:
        report = db.get(FeedbackReport, record_id)
        return {
            "report": {
                "status": report.status,
                "category": report.category,
                "publication_eid": report.publication_eid,
                "created_at": report.created_at.isoformat(),
                "updated_at": report.updated_at.isoformat(),
                "resolved_at": report.resolved_at.isoformat() if report.resolved_at else None,
            } if report else None,
            "path": "/feedback-reports",
        }
    return {
        "reports_by_status": dict(db.execute(
            select(FeedbackReport.status, func.count()).group_by(FeedbackReport.status)
        ).all()),
        "path": "/feedback-reports",
    }


def workflow(
    db: Session, section: str, record_id: UUID | None, query: str,
) -> dict[str, Any]:
    if section == "imports":
        return _imports(db, record_id, query)
    if section == "affiliations":
        return _affiliations(db, record_id)
    if section == "matching":
        return _matching(db)
    if section == "audit":
        return _audit(db, record_id, query)
    if section == "feedback":
        return _feedback(db, record_id)
    return {"error": "Hãy chọn imports, affiliations, matching, audit hoặc feedback."}
