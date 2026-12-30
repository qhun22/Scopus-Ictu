"""Set-based, read-only queries for canonical publications."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import String, cast, func, or_, select
from sqlalchemy.orm import Session

from app.models.affiliation import (
    Organization,
    PublicationAuthorAffiliation,
    PublicationAuthorAffiliationResolution,
)
from app.models.affiliation_override import PublicationAuthorAffiliationOverride
from app.models.candidate import LecturerScopusCandidateReview
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport
from app.schemas.publication_api import (
    AffiliationOrganizationRead,
    AffiliationOverrideRead,
    AffiliationProvenanceRead,
    AffiliationResolutionRead,
    AffiliationSummaryRead,
    AuthorAffiliationRead,
    LinkEvidenceBasisRead,
    LinkReviewDecisionRead,
    PublicationAuthorRead,
    PublicationDetailResponse,
    PublicationFilterOption,
    PublicationFilterOptions,
    PublicationLecturerLinkRead,
    PublicationListAuthor,
    PublicationListItem,
    PublicationListResponse,
    PublicationProvenanceRead,
)
from app.services.identity_evidence_basis import evidence_basis_by_identity
from app.services.publication_exploration import (
    author_position,
    build_bibtex,
    complete_author_list,
    exploration_statistics,
    load_authors,
    load_sources,
    publication_category,
    supplement,
)
from app.services.text_folding import fold_text, folded

DEFAULT_PAGE_SIZE = 20
MAX_PAGE_SIZE = 100


def _trim_optional(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def _escaped_substring(value: str) -> str:
    """Escape LIKE control characters while preserving literal substring search."""

    escaped = value.replace("\\", "\\\\")
    escaped = escaped.replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _author_name_match_exists(pattern: str):
    # Publications with a matching author name (diacritic/case-insensitive
    # substring over the Scopus preferred name — not a lecturer lookup).
    return (
        select(PublicationAuthor.id)
        .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
        .where(
            PublicationAuthor.publication_id == Publication.id,
            folded(ScopusAuthor.preferred_name).like(fold_text(pattern), escape="\\"),
        )
        .exists()
    )


def _author_scopus_id_match_exists(pattern: str):
    # Used only by the dedicated Scopus Author ID filter from Author Lookup,
    # never by the publication free-text search box.
    return (
        select(PublicationAuthor.id)
        .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
        .where(
            PublicationAuthor.publication_id == Publication.id,
            ScopusAuthor.scopus_id.ilike(pattern, escape="\\"),
        )
        .exists()
    )


def _missing_doi_condition():
    return or_(Publication.doi.is_(None), func.btrim(Publication.doi) == "")


def _keyword_match_exists(pattern: str):
    # Search only allowlisted keyword cells in linked sources, never arbitrary raw JSON.
    return (
        select(PublicationRawSource.id)
        .join(RawScopusRecord, RawScopusRecord.id == PublicationRawSource.raw_record_id)
        .where(
            PublicationRawSource.publication_id == Publication.id,
            or_(*(
                folded(RawScopusRecord.raw_payload[header].astext).like(
                    fold_text(pattern), escape="\\"
                ) for header in ("Author Keywords", "Index Keywords")
            )),
        )
        .exists()
    )


def publication_filters(
    *,
    q: str | None,
    year: int | None,
    document_type: str | None,
    publication_stage: str | None,
    open_access_status: str | None,
    scopus_id: str | None = None,
    author_name: str | None = None,
    missing_doi: bool | None = None,
) -> list[object]:
    conditions: list[object] = []
    trimmed_q = _trim_optional(q)
    if trimmed_q is not None:
        pattern = _escaped_substring(trimmed_q)
        conditions.append(
            or_(
                folded(Publication.title).like(fold_text(pattern), escape="\\"),
                Publication.eid.ilike(pattern, escape="\\"),
                Publication.doi.ilike(pattern, escape="\\"),
                cast(Publication.year, String).ilike(pattern, escape="\\"),
                folded(Publication.source_title).like(fold_text(pattern), escape="\\"),
                folded(Publication.volume).like(fold_text(pattern), escape="\\"),
                folded(Publication.document_type).like(fold_text(pattern), escape="\\"),
                folded(Publication.publication_stage).like(fold_text(pattern), escape="\\"),
                folded(Publication.open_access_status).like(fold_text(pattern), escape="\\"),
                _keyword_match_exists(pattern),
            )
        )

    trimmed_scopus_id = _trim_optional(scopus_id)
    if trimmed_scopus_id is not None:
        # Publications in which this Scopus author appears (any position).
        conditions.append(
            select(PublicationAuthor.id)
            .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
            .where(
                PublicationAuthor.publication_id == Publication.id,
                ScopusAuthor.scopus_id == trimmed_scopus_id,
            )
            .exists()
        )

    trimmed_author_name = _trim_optional(author_name)
    if trimmed_author_name is not None:
        conditions.append(_author_name_match_exists(_escaped_substring(trimmed_author_name)))

    if year is not None:
        conditions.append(Publication.year == year)

    for column, value in (
        (Publication.document_type, document_type),
        (Publication.publication_stage, publication_stage),
        (Publication.open_access_status, open_access_status),
    ):
        trimmed = _trim_optional(value)
        if trimmed is not None:
            conditions.append(column == trimmed)

    if missing_doi:
        conditions.append(_missing_doi_condition())

    return conditions


def _list_statement(
    *,
    q: str | None,
    year: int | None,
    document_type: str | None,
    publication_stage: str | None,
    open_access_status: str | None,
    scopus_id: str | None = None,
    author_name: str | None = None,
    missing_doi: bool | None = None,
):
    return select(Publication).where(
        *publication_filters(
            q=q,
            year=year,
            document_type=document_type,
            publication_stage=publication_stage,
            open_access_status=open_access_status,
            scopus_id=scopus_id,
            author_name=author_name,
            missing_doi=missing_doi,
        )
    )


def list_publications(
    session: Session,
    *,
    page: int = 1,
    page_size: int = DEFAULT_PAGE_SIZE,
    q: str | None = None,
    year: int | None = None,
    document_type: str | None = None,
    publication_stage: str | None = None,
    open_access_status: str | None = None,
    scopus_id: str | None = None,
    author_name: str | None = None,
    missing_doi: bool | None = None,
) -> PublicationListResponse:
    """Return a deterministic page of canonical publications without writes."""

    statement = _list_statement(
        q=q,
        year=year,
        document_type=document_type,
        publication_stage=publication_stage,
        open_access_status=open_access_status,
        scopus_id=scopus_id,
        author_name=author_name,
        missing_doi=missing_doi,
    )
    total = session.scalar(
        select(func.count()).select_from(statement.order_by(None).subquery())
    ) or 0

    rows = session.scalars(
        statement.order_by(
            Publication.year.desc().nullslast(),
            Publication.eid.asc(),
        )
        .offset((page - 1) * page_size)
        .limit(page_size)
    ).all()

    statistics = exploration_statistics(
        session, list(session.scalars(statement).all()), scopus_id=_trim_optional(scopus_id)
    )
    statistics["data_updated_at"] = session.scalar(select(func.max(Publication.updated_at)))

    page_ids = [row.id for row in rows]
    page_authors = load_authors(session, page_ids)
    approved_positions = _approved_link_positions(session, page_ids)

    return PublicationListResponse(
        items=[
            PublicationListItem(
                publication_id=row.id,
                eid=row.eid,
                doi=row.doi,
                title=row.title,
                source_title=row.source_title,
                year=row.year,
                cited_by_count=row.cited_by_count,
                document_type=row.document_type,
                publication_stage=row.publication_stage,
                open_access_status=row.open_access_status,
                author_names=[a.preferred_name for a in page_authors[row.id] if a.preferred_name],
                volume=row.volume,
                issue=row.issue,
                art_no=row.art_no,
                page_start=row.page_start,
                page_end=row.page_end,
                authors=[
                    PublicationListAuthor(
                        author_order=a.author_order,
                        scopus_id=a.scopus_id,
                        preferred_name=a.preferred_name,
                        approved_ictu_link=(row.id, a.author_order) in approved_positions,
                    )
                    for a in page_authors[row.id]
                    if a.preferred_name
                ],
            )
            for row in rows
        ],
        total=int(total),
        page=page,
        page_size=page_size,
        exploration_statistics=statistics,
    )



def _distinct_value_counts(
    session: Session, column, extra_conditions: Sequence[object] = ()
) -> list[PublicationFilterOption]:
    rows = session.execute(
        select(column, func.count())
        .where(column.isnot(None), func.btrim(column) != "", *extra_conditions)
        .group_by(column)
        .order_by(func.count().desc(), column.asc())
    ).all()
    return [PublicationFilterOption(value=value, count=int(count)) for value, count in rows]


def get_publication_filter_options(
    session: Session,
    *,
    q: str | None = None,
    year: int | None = None,
    document_type: str | None = None,
    publication_stage: str | None = None,
    open_access_status: str | None = None,
    scopus_id: str | None = None,
    author_name: str | None = None,
    missing_doi: bool | None = None,
) -> PublicationFilterOptions:
    """Values for the publication list's filter dropdowns, each counted within
    the scope of whatever OTHER filters are already applied (standard faceted
    search) — not that dropdown's own filter, so every option stays pickable.
    With no filters applied yet, this is the same as the dataset-wide counts."""

    base = dict(
        q=q,
        year=year,
        document_type=document_type,
        publication_stage=publication_stage,
        open_access_status=open_access_status,
        scopus_id=scopus_id,
        author_name=author_name,
        missing_doi=missing_doi,
    )

    def conditions_excluding(**override: object) -> list[object]:
        return publication_filters(**{**base, **override})

    years = session.scalars(
        select(Publication.year)
        .where(Publication.year.isnot(None), *conditions_excluding(year=None))
        .distinct()
        .order_by(Publication.year.desc())
    ).all()

    year_scope = conditions_excluding(year=None)
    by_year: dict[int, dict[str, int]] = {}
    for year_value, dtype, n in session.execute(
        select(Publication.year, Publication.document_type, func.count())
        .where(Publication.year.isnot(None), *year_scope)
        .group_by(Publication.year, Publication.document_type)
        .order_by(Publication.year.asc())
    ):
        key = (dtype or "").strip()
        bucket = by_year.setdefault(int(year_value), {})
        bucket[key] = bucket.get(key, 0) + int(n)
    unknown_year_count = session.scalar(
        select(func.count()).select_from(Publication).where(Publication.year.is_(None), *year_scope)
    ) or 0

    missing_doi_count = session.scalar(
        select(func.count())
        .select_from(Publication)
        .where(_missing_doi_condition(), *conditions_excluding(missing_doi=None))
    ) or 0

    return PublicationFilterOptions(
        years=list(years),
        document_types=_distinct_value_counts(
            session, Publication.document_type, conditions_excluding(document_type=None)
        ),
        publication_stages=_distinct_value_counts(
            session, Publication.publication_stage, conditions_excluding(publication_stage=None)
        ),
        open_access_statuses=_distinct_value_counts(
            session, Publication.open_access_status, conditions_excluding(open_access_status=None)
        ),
        missing_doi_count=int(missing_doi_count),
        year_counts=[
            {"year": y, "count": sum(types.values()), "document_types": types}
            for y, types in sorted(by_year.items())
        ],
        unknown_year_count=int(unknown_year_count),
    )


def _author_rows(
    session: Session, publication_id: uuid.UUID
) -> Sequence[tuple[uuid.UUID, int, str, str]]:
    return session.execute(
        select(
            PublicationAuthor.id,
            PublicationAuthor.author_order,
            ScopusAuthor.scopus_id,
            ScopusAuthor.preferred_name,
        )
        .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
        .where(PublicationAuthor.publication_id == publication_id)
        .order_by(
            PublicationAuthor.author_order.asc(),
            ScopusAuthor.scopus_id.asc(),
        )
    ).all()


def _override_rows(
    session: Session, publication_author_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, list[PublicationAuthorAffiliationOverride]]:
    """ACTIVE overrides only, grouped by position — a REVOKED row is
    ADMIN-only history, never shown in the public-safe publication detail."""

    if not publication_author_ids:
        return {}
    rows = session.scalars(
        select(PublicationAuthorAffiliationOverride).where(
            PublicationAuthorAffiliationOverride.publication_author_id.in_(publication_author_ids),
            PublicationAuthorAffiliationOverride.status == "ACTIVE",
        )
    ).all()
    grouped: dict[uuid.UUID, list[PublicationAuthorAffiliationOverride]] = {}
    for r in rows:
        grouped.setdefault(r.publication_author_id, []).append(r)
    return grouped


def _override_read(row: PublicationAuthorAffiliationOverride) -> AffiliationOverrideRead:
    return AffiliationOverrideRead(
        affiliation_text=row.affiliation_text,
        confidence=row.confidence,
        evidence_url=row.evidence_url,
        reason=row.reason,
        updated_at=row.updated_at,
    )


from app.services.publication_exclusions import not_excluded  # noqa: E402


def _approved_lecturer_link_rows(
    session: Session, publication_id: uuid.UUID
) -> Sequence[
    tuple[uuid.UUID, int, str, str, str | None, str | None, str | None, str | None, uuid.UUID]
]:
    return session.execute(
        select(
            LecturerScopusIdentity.id,
            PublicationAuthor.author_order,
            ScopusAuthor.scopus_id,
            Lecturer.full_name,
            Lecturer.staff_code,
            Lecturer.department,
            Lecturer.faculty,
            Lecturer.orcid,
            Lecturer.id,
        )
        .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
        .join(
            LecturerScopusIdentity,
            LecturerScopusIdentity.scopus_author_id == ScopusAuthor.id,
        )
        .join(Lecturer, Lecturer.id == LecturerScopusIdentity.lecturer_id)
        .where(
            PublicationAuthor.publication_id == publication_id,
            LecturerScopusIdentity.status == "APPROVED",
            not_excluded(LecturerScopusIdentity.lecturer_id, PublicationAuthor.publication_id),
        )
        .order_by(
            PublicationAuthor.author_order.asc(),
            ScopusAuthor.scopus_id.asc(),
            Lecturer.full_name.asc(),
        )
    ).all()


def _approved_link_positions(
    session: Session, publication_ids: Sequence[uuid.UUID]
) -> set[tuple[uuid.UUID, int]]:
    """(publication_id, author_order) pairs backed by an APPROVED, non-excluded lecturer link."""

    if not publication_ids:
        return set()
    rows = session.execute(
        select(PublicationAuthor.publication_id, PublicationAuthor.author_order)
        .join(
            LecturerScopusIdentity,
            LecturerScopusIdentity.scopus_author_id == PublicationAuthor.scopus_author_id,
        )
        .where(
            PublicationAuthor.publication_id.in_(publication_ids),
            LecturerScopusIdentity.status == "APPROVED",
            not_excluded(LecturerScopusIdentity.lecturer_id, PublicationAuthor.publication_id),
        )
    ).all()
    return {(pid, order) for pid, order in rows}


def _accept_decisions_by_identity(
    session: Session, identity_ids: Sequence[uuid.UUID]
) -> dict[uuid.UUID, LinkReviewDecisionRead]:
    """The ACCEPT review that created each identity (earliest if ever more than one)."""

    if not identity_ids:
        return {}
    decisions: dict[uuid.UUID, LinkReviewDecisionRead] = {}
    for identity_id, created_at, reason in session.execute(
        select(
            LecturerScopusCandidateReview.resulting_identity_id,
            LecturerScopusCandidateReview.created_at,
            LecturerScopusCandidateReview.reason,
        )
        .where(
            LecturerScopusCandidateReview.resulting_identity_id.in_(set(identity_ids)),
            LecturerScopusCandidateReview.action == "ACCEPT",
        )
        .order_by(LecturerScopusCandidateReview.created_at.asc(), LecturerScopusCandidateReview.id.asc())
    ).all():
        decisions.setdefault(identity_id, LinkReviewDecisionRead(decided_at=created_at, reason=reason))
    return decisions


def _provenance_rows(
    session: Session, publication_id: uuid.UUID
) -> Sequence[tuple[str, str, int, datetime]]:
    return session.execute(
        select(
            ScopusImport.file_name,
            ScopusImport.file_sha256,
            RawScopusRecord.row_number,
            ScopusImport.created_at,
        )
        .join(RawScopusRecord, RawScopusRecord.import_id == ScopusImport.id)
        .join(
            PublicationRawSource,
            PublicationRawSource.raw_record_id == RawScopusRecord.id,
        )
        .where(PublicationRawSource.publication_id == publication_id)
        .order_by(
            ScopusImport.created_at.asc(),
            ScopusImport.id.asc(),
            RawScopusRecord.row_number.asc(),
            RawScopusRecord.id.asc(),
        )
    ).all()


_STATUS_RANK = {"VERIFIED": 2, "CORROBORATED": 1, "UNRESOLVED": 0}


def _affiliation_blocks(session: Session, publication_id: uuid.UUID) -> dict[int, dict]:
    """Per author_order affiliation data, from two set-based queries.

    Affiliations are loaded separately from authors, so many affiliations can
    never duplicate, drop or reorder authors.  Only the latest resolution per
    (author position, source system) is current.
    """

    res_rows = session.execute(
        select(PublicationAuthor.author_order, PublicationAuthorAffiliationResolution)
        .join(
            PublicationAuthorAffiliationResolution,
            PublicationAuthorAffiliationResolution.publication_author_id == PublicationAuthor.id,
        )
        .where(PublicationAuthor.publication_id == publication_id)
        .order_by(
            PublicationAuthor.author_order.asc(),
            PublicationAuthorAffiliationResolution.source_system.asc(),
            PublicationAuthorAffiliationResolution.created_at.desc(),
            PublicationAuthorAffiliationResolution.id.asc(),
        )
    ).all()
    current: dict[tuple[int, str], PublicationAuthorAffiliationResolution] = {}
    for order, res in res_rows:
        current.setdefault((order, res.source_system), res)  # first row = newest
    aff_by_res: dict[uuid.UUID, list[tuple[PublicationAuthorAffiliation, Organization | None]]] = {}
    ids = [r.id for r in current.values() if r.link_status != "UNRESOLVED"]
    if ids:
        for aff, org in session.execute(
            select(PublicationAuthorAffiliation, Organization)
            .outerjoin(Organization, Organization.id == PublicationAuthorAffiliation.organization_id)
            .where(PublicationAuthorAffiliation.resolution_id.in_(ids))
            .order_by(PublicationAuthorAffiliation.resolution_id, PublicationAuthorAffiliation.ord)
        ).all():
            aff_by_res.setdefault(aff.resolution_id, []).append((aff, org))

    blocks: dict[int, dict] = {}
    for (order, _source), res in sorted(current.items(), key=lambda kv: (kv[0][0], kv[0][1])):
        block = blocks.setdefault(order, {"resolutions": [], "affiliations": []})
        block["resolutions"].append(
            AffiliationResolutionRead(
                source_system=res.source_system,
                link_status=res.link_status,
                link_method=res.link_method,
                unresolved_reason=res.unresolved_reason,
                affiliation_presence=res.affiliation_presence,
                retrieved_at=res.retrieved_at,
                source_work_id=res.source_work_id,
            )
        )
        if res.link_status == "UNRESOLVED":
            continue
        # one item per raw string; organizations attached to the same raw string are grouped
        groups: dict[object, AuthorAffiliationRead] = {}
        for aff, org in aff_by_res.get(res.id, []):
            gkey = aff.raw_index if aff.raw_index is not None else ("org", aff.id)
            item = groups.get(gkey)
            if item is None:
                item = AuthorAffiliationRead(
                    link_status=res.link_status,
                    source_system=res.source_system,
                    raw_affiliation_text=aff.raw_affiliation_text,
                    organizations=[],
                    retrieved_at=res.retrieved_at,
                    provenance=AffiliationProvenanceRead(
                        link_method=res.link_method,
                        source_work_id=res.source_work_id,
                        source_doi=res.source_doi,
                        external_position=res.external_position,
                        external_author_name=res.external_author_name,
                        evidence=res.evidence or {},
                    ),
                )
                groups[gkey] = item
            if org is not None:
                item.organizations.append(
                    AffiliationOrganizationRead(
                        source_system=org.source_system,
                        source_org_id=org.source_org_id,
                        ror=org.ror,
                        display_name=org.display_name,
                        country_code=org.country_code,
                    )
                )
        block["affiliations"].extend(groups.values())
    for block in blocks.values():
        block["affiliations"].sort(key=lambda a: (-_STATUS_RANK[a.link_status], a.source_system))
    return blocks


def _apply_affiliations(
    authors: list[PublicationAuthorRead], blocks: dict[int, dict]
) -> AffiliationSummaryRead:
    counts = {"vw": 0, "vo": 0, "cw": 0, "co": 0, "un": 0, "nr": 0}
    for author in authors:
        block = blocks.get(author.author_order)
        if not block:
            counts["nr"] += 1
            continue
        resolutions = block["resolutions"]
        best = max(resolutions, key=lambda r: _STATUS_RANK[r.link_status]).link_status
        trusted = [r for r in resolutions if r.link_status != "UNRESOLVED"]
        best_has = any(r.link_status == best and r.affiliation_presence == "PRESENT" for r in resolutions)
        author.affiliation_status = best
        author.affiliation_resolutions = resolutions
        author.affiliations = block["affiliations"]
        if trusted:
            author.source_has_affiliation = any(r.affiliation_presence == "PRESENT" for r in trusted)
        if best == "VERIFIED":
            counts["vw" if best_has else "vo"] += 1
        elif best == "CORROBORATED":
            counts["cw" if best_has else "co"] += 1
        else:
            counts["un"] += 1
    n = len(authors)
    return AffiliationSummaryRead(
        authors=n,
        verified_with_affiliation=counts["vw"],
        verified_without_affiliation=counts["vo"],
        corroborated_with_affiliation=counts["cw"],
        corroborated_without_affiliation=counts["co"],
        unresolved=counts["un"],
        not_reconciled=counts["nr"],
        all_authors_verified_with_affiliation=n > 0 and counts["vw"] == n,
        all_authors_verified_or_corroborated_with_affiliation=n > 0 and counts["vw"] + counts["cw"] == n,
    )


def get_publication_detail(
    session: Session, *, eid: str
) -> PublicationDetailResponse | None:
    """Return canonical metadata and safe, set-based detail relationships."""

    publication = session.scalar(select(Publication).where(Publication.eid == eid))
    if publication is None:
        return None

    author_rows = _author_rows(session, publication.id)
    overrides = _override_rows(session, [row[0] for row in author_rows])
    authors = [
        PublicationAuthorRead(
            author_order=author_order,
            scopus_id=scopus_id,
            preferred_name=preferred_name,
            affiliation_overrides=[_override_read(o) for o in overrides.get(publication_author_id, [])],
        )
        for publication_author_id, author_order, scopus_id, preferred_name in author_rows
    ]
    affiliation_summary = _apply_affiliations(authors, _affiliation_blocks(session, publication.id))
    link_rows = _approved_lecturer_link_rows(session, publication.id)
    identity_ids = [row[0] for row in link_rows]
    basis_by_identity = evidence_basis_by_identity(session, identity_ids)
    decision_by_identity = _accept_decisions_by_identity(session, identity_ids)
    lecturer_links = [
        PublicationLecturerLinkRead(
            author_order=author_order,
            scopus_id=scopus_id,
            full_name=full_name,
            lecturer_id=lecturer_id,
            staff_code=staff_code,
            department=department,
            faculty=faculty,
            orcid=orcid,
            evidence_basis=LinkEvidenceBasisRead(**basis_by_identity[identity_id]),
            review_decision=decision_by_identity.get(identity_id),
        )
        for (
            identity_id,
            author_order,
            scopus_id,
            full_name,
            staff_code,
            department,
            faculty,
            orcid,
            lecturer_id,
        ) in link_rows
    ]
    lecturer_name_by_order = {link.author_order: link.full_name for link in lecturer_links}
    for author in authors:
        author.ictu_lecturer_name = lecturer_name_by_order.get(author.author_order)
    provenance = [
        PublicationProvenanceRead(
            file_name=file_name,
            file_sha256=file_sha256,
            row_number=row_number,
            imported_at=imported_at,
        )
        for file_name, file_sha256, row_number, imported_at in _provenance_rows(
            session, publication.id
        )
    ]

    source_rows = load_sources(session, [publication.id])[publication.id]
    complete = complete_author_list(authors, source_rows)
    return PublicationDetailResponse(
        publication_id=publication.id,
        eid=publication.eid,
        doi=publication.doi,
        title=publication.title,
        source_title=publication.source_title,
        year=publication.year,
        volume=publication.volume,
        issue=publication.issue,
        art_no=publication.art_no,
        page_start=publication.page_start,
        page_end=publication.page_end,
        cited_by_count=publication.cited_by_count,
        document_type=publication.document_type,
        publication_stage=publication.publication_stage,
        open_access_status=publication.open_access_status,
        authors=authors,
        affiliation_summary=affiliation_summary,
        approved_lecturer_links=lecturer_links,
        provenance=provenance,
        source_supplement=supplement(source_rows),
        bibtex=build_bibtex(publication, authors, source_rows),
        author_list_complete=complete,
        publication_category=publication_category(publication, source_rows),
        author_positions={
            a.author_order: author_position([a.author_order], authors, complete) for a in authors
        },
    )


__all__ = [
    "DEFAULT_PAGE_SIZE",
    "MAX_PAGE_SIZE",
    "get_publication_detail",
    "list_publications",
    "publication_filters",
]
