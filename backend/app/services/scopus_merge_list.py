"""Internal merge review report and a conservative, confirmed-only Scopus submission list.

Counts describe imported canonical publications, not the whole Scopus catalogue. This module
only reads: it never chooses a primary identity, confirms a link, or merges author IDs.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.models.candidate import LecturerScopusCandidate
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import PublicationAuthor, ScopusAuthor
from app.services.primary_scopus_identity import explicit_primary
from app.services.publication_exclusions import not_excluded
from app.services.text_folding import fold_text


# Shown to the reviewer but never blocking the submission list.
INFO_ONLY_WARNINGS = frozenset({"ZERO_PUBLICATION_COUNT"})


@dataclass
class MergeId:
    scopus_id: str
    publication_count: int


@dataclass
class MergeRow:
    lecturer_id: uuid.UUID
    full_name: str
    email: str | None
    faculty: str | None
    ids: list[MergeId]
    keep_scopus_id: str                      # legacy: deterministic most-papers ID, NOT a verdict
    chosen_primary_scopus_id: str | None     # set by a reviewer; may differ from keep_scopus_id
    pending_scopus_ids: list[str] = field(default_factory=list)  # proposed, not yet approved
    distinct_publication_count: int = 0      # canonical UUID union, exclusions applied
    conflicting_scopus_ids: list[str] = field(default_factory=list)

    @property
    def total_publications(self) -> int:
        """Legacy sum across IDs (may overlap). Use distinct_publication_count for the person."""
        return sum(i.publication_count for i in self.ids)

    @property
    def confirmed_primary_scopus_id(self) -> str | None:
        return next((i.scopus_id for i in self.ids
                     if i.scopus_id == self.chosen_primary_scopus_id), None)

    @property
    def top_scopus_ids(self) -> list[str]:
        maximum = max((i.publication_count for i in self.ids), default=0)
        return sorted(i.scopus_id for i in self.ids if i.publication_count == maximum)

    @property
    def has_max_publication_tie(self) -> bool:
        return len(self.top_scopus_ids) > 1

    @property
    def suggested_primary_scopus_id(self) -> str | None:
        if len(self.top_scopus_ids) == 1 and max(
                (i.publication_count for i in self.ids), default=0) > 0:
            return self.top_scopus_ids[0]
        return None

    @property
    def ordered_ids(self) -> list[MergeId]:
        confirmed = self.confirmed_primary_scopus_id
        return sorted(self.ids, key=lambda i: (
            i.scopus_id != confirmed, -i.publication_count, i.scopus_id))

    @property
    def warning_codes(self) -> list[str]:
        codes = []
        if len(self.ids) < 2:
            codes.append("NOT_MULTIPLE_IDS")
        if self.confirmed_primary_scopus_id is None:
            codes.append("NO_CONFIRMED_PRIMARY")
        if self.chosen_primary_scopus_id and self.confirmed_primary_scopus_id is None:
            codes.append("INVALID_CONFIRMED_PRIMARY")
        if (self.confirmed_primary_scopus_id
                and self.confirmed_primary_scopus_id not in self.top_scopus_ids):
            codes.append("PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS")
        # A tie only blocks while nobody has chosen between the tied IDs. Once a reviewer has
        # hand-verified a primary that is one of the tied IDs, the tie is settled (the note
        # still mentions it); a primary outside the tie is caught by the warning above.
        if (self.has_max_publication_tie
                and self.confirmed_primary_scopus_id not in self.top_scopus_ids):
            codes.append("MAX_PUBLICATION_COUNT_TIE")
        if any(i.publication_count == 0 for i in self.ids):
            codes.append("ZERO_PUBLICATION_COUNT")
        if not any(i.publication_count > 0 for i in self.ids):
            codes.append("NO_PUBLICATION_BASIS")
        if self.pending_scopus_ids:
            codes.append("PENDING_IDS")
        if self.conflicting_scopus_ids:
            codes.append("IDENTITY_CONFLICT")
        return codes

    @property
    def ready_for_scopus(self) -> bool:
        # Conservative: an explicit primary is necessary and every blocking warning stays in
        # internal review. A 0-paper approved ID is information only (Scopus often keeps no
        # paper under an old, merged ID); a group with no paper at all still blocks.
        # This is an export filter, never a new review decision.
        return not [c for c in self.warning_codes if c not in INFO_ONLY_WARNINGS]

    @property
    def line(self) -> str:
        ids = " ".join(f"{i.scopus_id} ({i.publication_count})" for i in self.ordered_ids)
        who = f"{self.full_name} {self.email}" if self.email else self.full_name
        return f"{who} {ids}"

    @property
    def note(self) -> str:
        notes = []
        codes = self.warning_codes
        if "NO_CONFIRMED_PRIMARY" in codes:
            notes.append("Chưa có ID chính được xác nhận")
        if "INVALID_CONFIRMED_PRIMARY" in codes:
            notes.append("ID chính đã chọn không còn thuộc nhóm ID đã duyệt")
        if "PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS" in codes:
            notes.append(
                f"ID chính đã chọn ({self.chosen_primary_scopus_id}) khác ID nhiều bài nhất "
                f"({self.keep_scopus_id})")
        empty = [i.scopus_id for i in self.ids if i.publication_count == 0]
        if empty:
            notes.append("ID chưa có bài trong dữ liệu đã nhập (số bài chưa kiểm được): "
                         + ", ".join(empty))
        if self.pending_scopus_ids:
            notes.append("Còn ID chờ duyệt: " + ", ".join(self.pending_scopus_ids))
        if self.conflicting_scopus_ids:
            notes.append("ID có ứng viên chờ duyệt cho giảng viên khác: "
                         + ", ".join(self.conflicting_scopus_ids))
        if self.has_max_publication_tie:
            notes.append("Đồng hạng số bài cao nhất: " + ", ".join(self.top_scopus_ids))
        if "NO_PUBLICATION_BASIS" in codes:
            notes.append("Chưa đủ căn cứ dựa trên số bài")
        if "NOT_MULTIPLE_IDS" in codes:
            notes.append("Chưa có từ 2 ID đã duyệt để đề nghị gộp")
        return "; ".join(notes)


def build_merge_list(db: Session) -> list[MergeRow]:
    """Active lecturers with at least 2 APPROVED Scopus IDs (set-based queries, no per-row N+1
    except the explicit-primary lookup for the few lecturers concerned)."""

    count_rows = db.execute(
        select(LecturerScopusIdentity.lecturer_id, LecturerScopusIdentity.id,
               ScopusAuthor.scopus_id,
               func.count(func.distinct(PublicationAuthor.publication_id)))
        .join(Lecturer, Lecturer.id == LecturerScopusIdentity.lecturer_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        # Apply exclusions in ON so an identity with only excluded papers remains visible at 0.
        .outerjoin(PublicationAuthor, and_(
            PublicationAuthor.scopus_author_id == LecturerScopusIdentity.scopus_author_id,
            not_excluded(LecturerScopusIdentity.lecturer_id, PublicationAuthor.publication_id)))
        .where(LecturerScopusIdentity.status == "APPROVED", Lecturer.is_active.is_(True))
        .group_by(LecturerScopusIdentity.lecturer_id, LecturerScopusIdentity.id,
                  ScopusAuthor.scopus_id)
    ).all()
    by_lecturer: dict[uuid.UUID, dict[uuid.UUID, MergeId]] = defaultdict(dict)
    for lecturer_id, identity_id, scopus_id, count in count_rows:
        by_lecturer[lecturer_id][identity_id] = MergeId(scopus_id, int(count))
    multi = {lid: ids for lid, ids in by_lecturer.items() if len(ids) >= 2}
    if not multi:
        return []

    distinct_counts = dict(db.execute(
        select(LecturerScopusIdentity.lecturer_id,
               func.count(func.distinct(PublicationAuthor.publication_id)))
        .join(PublicationAuthor,
              PublicationAuthor.scopus_author_id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.status == "APPROVED",
               LecturerScopusIdentity.lecturer_id.in_(multi),
               not_excluded(LecturerScopusIdentity.lecturer_id, PublicationAuthor.publication_id))
        .group_by(LecturerScopusIdentity.lecturer_id)
    ).all())

    lecturers = {
        lec.id: lec for lec in db.scalars(select(Lecturer).where(Lecturer.id.in_(multi)))}
    pending: dict[uuid.UUID, list[str]] = defaultdict(list)
    for lid, sid in db.execute(
        select(LecturerScopusCandidate.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
        .where(LecturerScopusCandidate.status == "PENDING",
               LecturerScopusCandidate.lecturer_id.in_(multi))
        .order_by(ScopusAuthor.scopus_id)
    ).all():
        pending[lid].append(sid)

    conflicts: dict[uuid.UUID, list[str]] = defaultdict(list)
    for lid, sid in db.execute(
        select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id)
        .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
        .join(LecturerScopusCandidate,
              LecturerScopusCandidate.scopus_author_id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.status == "APPROVED",
               LecturerScopusIdentity.lecturer_id.in_(multi),
               LecturerScopusCandidate.status == "PENDING",
               LecturerScopusCandidate.lecturer_id != LecturerScopusIdentity.lecturer_id)
        .distinct()
        .order_by(ScopusAuthor.scopus_id)
    ).all():
        # An inactive competing profile can still have an unresolved proposal.
        conflicts[lid].append(sid)

    rows: list[MergeRow] = []
    for lid, ids in multi.items():
        ordered = sorted(ids.values(), key=lambda i: (-i.publication_count, i.scopus_id))
        chosen_identity = explicit_primary(db, lid)
        lec = lecturers[lid]
        rows.append(MergeRow(
            lecturer_id=lid, full_name=lec.full_name, email=lec.email, faculty=lec.faculty,
            ids=ordered, keep_scopus_id=ordered[0].scopus_id,
            chosen_primary_scopus_id=(
                ids[chosen_identity].scopus_id if chosen_identity in ids else None),
            pending_scopus_ids=pending.get(lid, []),
            distinct_publication_count=int(distinct_counts.get(lid, 0)),
            conflicting_scopus_ids=conflicts.get(lid, []),
        ))
    rows.sort(key=lambda r: (-len(r.ids), r.full_name))
    return rows


def to_text(rows: list[MergeRow]) -> str:
    """Keep the simple submission format; never silently drop a warning from an included row."""

    lines = [r.line for r in rows if r.ready_for_scopus]
    return "\n".join(lines) + ("\n" if lines else "")


def row_view(row: MergeRow) -> dict:
    """One backend contract for JSON/UI and system-only comparison rows."""
    return {
        "lecturer_id": str(row.lecturer_id), "full_name": row.full_name,
        "email": row.email, "faculty": row.faculty, "keep_scopus_id": row.keep_scopus_id,
        "chosen_primary_scopus_id": row.chosen_primary_scopus_id,
        "confirmed_primary_scopus_id": row.confirmed_primary_scopus_id,
        "suggested_primary_scopus_id": row.suggested_primary_scopus_id,
        "has_max_publication_tie": row.has_max_publication_tie,
        "ready_for_scopus": row.ready_for_scopus, "warning_codes": row.warning_codes,
        "ids": [{"scopus_id": i.scopus_id, "publication_count": i.publication_count}
                for i in row.ordered_ids],
        "total_publications": row.total_publications,
        "publication_count_sum": row.total_publications,
        "distinct_publication_count": row.distinct_publication_count,
        "pending_scopus_ids": row.pending_scopus_ids, "line": row.line, "note": row.note,
        "conflicting_scopus_ids": row.conflicting_scopus_ids,
    }


def report_view(rows: list[MergeRow]) -> dict:
    ready = sum(r.ready_for_scopus for r in rows)
    return {"total": len(rows), "items": [row_view(r) for r in rows],
            "ready_total": ready, "needs_review_total": len(rows) - ready,
            "text_scope": "READY_FOR_SCOPUS", "text": to_text(rows)}


def _cell(value: object) -> object:
    """Spreadsheet-safe cell: text starting with = + - @ is prefixed so Excel does not run it."""

    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def to_csv(rows: list[MergeRow]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["STT", "Họ tên", "Email", "Đơn vị", "Số ID", "ID nhiều bài nhất (tham khảo)",
                "ID chính đã xác nhận", "Các ID (số bài)", "Tổng cộng theo ID (có thể trùng)",
                "Dòng gửi Scopus (chỉ hồ sơ đủ điều kiện)", "Ghi chú",
                "Tổng công bố riêng biệt", "ID đề xuất (chưa phải xác nhận)", "Trạng thái"])
    for n, r in enumerate(rows, 1):
        w.writerow([_cell(v) for v in [
                    n, r.full_name, r.email or "", r.faculty or "", len(r.ids), r.keep_scopus_id,
                    r.confirmed_primary_scopus_id or "",
                    "; ".join(f"{i.scopus_id} ({i.publication_count})" for i in r.ordered_ids),
                    r.total_publications, r.line if r.ready_for_scopus else "", r.note,
                    r.distinct_publication_count, r.suggested_primary_scopus_id or "",
                    "Đủ điều kiện xuất gửi Scopus" if r.ready_for_scopus else "Cần rà soát"]])
    # UTF-8 with BOM so Excel shows Vietnamese correctly.
    text = buf.getvalue()
    return ("﻿" + text).encode("utf-8")


# ---------------------------------------------------------------------------
# Compare an external list (e.g. the university's merge guide table) with what the system knows.
# Read-only: nothing is linked, merged or changed.
# ---------------------------------------------------------------------------

_SCOPUS_ID_RE = re.compile(r"(?<!\d)\d{8,11}(?!\d)")
_EMAIL_RE = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
_TITLE_RE = re.compile(r"^(?:(?:GS|PGS|TS|ThS|TSKH|KS|CN|ĐH)\.\s*)+", re.IGNORECASE)
_NON_LETTER_RE = re.compile(r"[\d\s().,;#|\t-]")
MAX_COMPARE_TEXT = 200_000
SYSTEM_ONLY_VERDICT = "Hệ thống phát hiện thêm (danh sách chưa có)"


@dataclass
class ListEntry:
    raw_name: str
    email: str | None
    scopus_ids: list[str]
    is_scopus_name: bool  # "Family, Given" as Scopus prints it: an ID lookup, not a person
    listed_counts: dict[str, int] = field(default_factory=dict)  # "ID (n)" as the list says


_LISTED_COUNT_RE = re.compile(r"(?<!\d)(\d{8,11})\s*\((\d{1,6})\)")


def _listed_counts(line: str) -> dict[str, int]:
    return {sid: int(n) for sid, n in _LISTED_COUNT_RE.findall(line)}


def parse_list(text: str) -> list[ListEntry]:
    """Accepts the merge lines ("Name ID (n) ID (n)"), a table copied from the web page
    (tab-separated, one ID per line under the person), or "Scopus name<TAB>ID<TAB>papers"."""

    entries: list[ListEntry] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        ids = _SCOPUS_ID_RE.findall(line)
        email = _EMAIL_RE.search(line)
        letters = _NON_LETTER_RE.sub("", _EMAIL_RE.sub("", line))
        if not letters and email is None:
            if ids and entries:          # continuation line: more IDs of the previous person
                entries[-1].scopus_ids += [i for i in ids if i not in entries[-1].scopus_ids]
                entries[-1].listed_counts.update(_listed_counts(line))
            continue
        if not ids and not email:
            continue                     # header or prose line
        first_cell = re.split(r"\t|\s{2,}", line)[0]
        name = _EMAIL_RE.sub("", first_cell)
        name = re.split(r"(?<!\d)\d{4,}", name)[0].strip(" ,;:-\t")
        entries.append(ListEntry(
            raw_name=name, email=email.group(0).lower() if email else None,
            scopus_ids=list(dict.fromkeys(ids)),
            is_scopus_name=email is None and "," in name,
            listed_counts=_listed_counts(line),
        ))
    return entries


@dataclass
class IdStatus:
    scopus_id: str
    in_data: bool                 # the ID appears in the imported Scopus CSV
    preferred_name: str | None
    publication_count: int
    approved_for: list[str] = field(default_factory=list)  # lecturers with an APPROVED link
    pending_for: list[str] = field(default_factory=list)   # lecturers with a PENDING candidate
    approved_profiles: list[dict] = field(default_factory=list)
    review_candidates: list[dict] = field(default_factory=list)


def _who(lec: Lecturer) -> str:
    return f"{lec.full_name} ({lec.email})" if lec.email else lec.full_name


def _id_statuses(db: Session, scopus_ids: set[str]) -> dict[str, IdStatus]:
    out = {sid: IdStatus(sid, False, None, 0) for sid in scopus_ids}
    if not scopus_ids:
        return out
    authors = db.execute(
        select(ScopusAuthor.id, ScopusAuthor.scopus_id, ScopusAuthor.preferred_name,
               func.count(func.distinct(PublicationAuthor.publication_id)))
        .outerjoin(PublicationAuthor, PublicationAuthor.scopus_author_id == ScopusAuthor.id)
        .where(ScopusAuthor.scopus_id.in_(scopus_ids))
        .group_by(ScopusAuthor.id, ScopusAuthor.scopus_id, ScopusAuthor.preferred_name)
    ).all()
    by_author: dict[uuid.UUID, IdStatus] = {}
    for aid, sid, name, count in authors:
        st = out[sid]
        st.in_data = int(count) > 0
        st.preferred_name = name if name and name != sid else None
        st.publication_count = int(count)
        by_author[aid] = st
    if by_author:
        for aid, lec in db.execute(
            select(LecturerScopusIdentity.scopus_author_id, Lecturer)
            .join(Lecturer, Lecturer.id == LecturerScopusIdentity.lecturer_id)
            .where(LecturerScopusIdentity.status == "APPROVED",
                   LecturerScopusIdentity.scopus_author_id.in_(by_author))
        ).all():
            by_author[aid].approved_for.append(_who(lec))
            by_author[aid].approved_profiles.append({
                "lecturer_id": str(lec.id), "full_name": lec.full_name,
                "is_active": lec.is_active})
        for aid, lec, candidate_id, candidate_status, candidate_version in db.execute(
            select(LecturerScopusCandidate.scopus_author_id, Lecturer,
                   LecturerScopusCandidate.id, LecturerScopusCandidate.status,
                   LecturerScopusCandidate.version)
            .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
            .where(LecturerScopusCandidate.scopus_author_id.in_(by_author))
            .order_by(LecturerScopusCandidate.id)
        ).all():
            if candidate_status == "PENDING":
                by_author[aid].pending_for.append(_who(lec))
            by_author[aid].review_candidates.append({
                "candidate_id": str(candidate_id), "lecturer_id": str(lec.id),
                "full_name": lec.full_name, "is_active": lec.is_active,
                "status": candidate_status, "version": candidate_version})
    return out


def _find_lecturer(db: Session, entry: ListEntry,
                   active: list[Lecturer]) -> tuple[Lecturer | None, str]:
    if entry.email:
        lec = db.scalars(select(Lecturer).where(func.lower(Lecturer.email) == entry.email)).first()
        if lec is not None:
            return lec, "email"
    name = fold_text(_TITLE_RE.sub("", entry.raw_name)).strip()
    if not name:
        return None, "không có tên"
    same = [lec for lec in active if fold_text(lec.full_name) == name]
    if len(same) == 1:
        return same[0], "họ tên"
    return None, ("trùng tên nhiều hồ sơ" if same else "không tìm thấy")


def _approved_ids(db: Session, lecturer_id: uuid.UUID) -> list[str]:
    return list(db.scalars(
        select(ScopusAuthor.scopus_id)
        .join(LecturerScopusIdentity, LecturerScopusIdentity.scopus_author_id == ScopusAuthor.id)
        .where(LecturerScopusIdentity.lecturer_id == lecturer_id,
               LecturerScopusIdentity.status == "APPROVED")))


def _approved_identity_map(db: Session,
                           lecturer_ids: set[uuid.UUID]) -> dict[uuid.UUID, dict[str, str]]:
    """lecturer -> {scopus_id: identity_id} for APPROVED links (one query)."""
    out: dict[uuid.UUID, dict[str, str]] = defaultdict(dict)
    if lecturer_ids:
        for lid, sid, iid in db.execute(
            select(LecturerScopusIdentity.lecturer_id, ScopusAuthor.scopus_id,
                   LecturerScopusIdentity.id)
            .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusIdentity.scopus_author_id)
            .where(LecturerScopusIdentity.status == "APPROVED",
                   LecturerScopusIdentity.lecturer_id.in_(lecturer_ids))
        ).all():
            out[lid][sid] = str(iid)
    return out


# Simple per-ID state for the compare screen (one word each; details stay in review links).
ID_LINKED = "LINKED"        # approved for this lecturer: "có trong hệ thống"
ID_MISSING = "MISSING"      # not approved for this lecturer: an ADMIN may accept it explicitly
ID_OTHER = "OTHER"          # approved for another lecturer: never offered for acceptance here
ID_DECIDED = "DECIDED"      # an earlier review decision (e.g. REJECTED) for this pair stands


def _id_rows(lecturer_id: uuid.UUID | None, listed: list[str], listed_counts: dict[str, int],
             linked: dict[str, str], report: MergeRow | None,
             status: dict[str, IdStatus]) -> dict:
    """Compact rows: listed IDs in list order, then approved IDs the list did not mention.

    Read-only. ``suggested_primary_scopus_id`` is the existing most-papers suggestion (none on
    a tie); nothing is chosen or linked here.
    """
    report_counts = {i.scopus_id: i.publication_count for i in report.ids} if report else {}
    lid = str(lecturer_id) if lecturer_id else None
    rows = []
    for sid in [*listed, *sorted((s for s in linked if s not in listed),
                                 key=lambda s: (-report_counts.get(s, 0), s))]:
        st = status.get(sid) or IdStatus(sid, False, None, 0)
        mine = [c for c in st.review_candidates if c["lecturer_id"] == lid]
        others = [p for p in st.approved_profiles if p["lecturer_id"] != lid]
        if sid in linked:
            state = ID_LINKED
        elif others:
            state = ID_OTHER
        elif any(c["status"] not in ("PENDING",) for c in mine):
            state = ID_DECIDED
        else:
            state = ID_MISSING
        if sid in report_counts:
            count = report_counts[sid]
        elif st.in_data:
            count = st.publication_count
        else:
            count = listed_counts.get(sid, 0)
        rows.append({
            "scopus_id": sid, "state": state, "publication_count": count,
            "listed_count": listed_counts.get(sid), "in_list": sid in listed,
            "in_data": st.in_data, "identity_id": linked.get(sid),
            "pending": any(c["status"] == "PENDING" for c in mine),
            "decided_status": next((c["status"] for c in mine if c["status"] != "PENDING"), None),
            "owners": [p["full_name"] for p in others],
            "candidate_id": next((c["candidate_id"] for c in mine), None),
            "candidate_version": next((c.get("version") for c in mine), None),
        })
    return {
        "id_rows": rows,
        "primary_scopus_id": report.confirmed_primary_scopus_id if report else None,
        "suggested_primary_scopus_id": report.suggested_primary_scopus_id if report else None,
    }


def compare_list(db: Session, text: str) -> dict:
    entries = parse_list(text)
    active = list(db.scalars(select(Lecturer).where(Lecturer.is_active.is_(True))))
    every_id = {sid for e in entries for sid in e.scopus_ids}
    people, lookups = [], []
    for e in entries:
        if e.is_scopus_name:
            lookups.append(e)
            continue
        lec, how = _find_lecturer(db, e, active)
        ours = _approved_ids(db, lec.id) if lec is not None else []
        every_id |= set(ours)
        people.append((e, lec, how, ours))
    merge_rows = build_merge_list(db)
    scope_ids = {lec.id for _, lec, _, _ in people if lec is not None}
    scope_ids.update(r.lecturer_id for r in merge_rows)
    pending: dict[uuid.UUID, list[str]] = defaultdict(list)
    if scope_ids:
        for lid, sid in db.execute(
            select(LecturerScopusCandidate.lecturer_id, ScopusAuthor.scopus_id)
            .join(ScopusAuthor, ScopusAuthor.id == LecturerScopusCandidate.scopus_author_id)
            .where(LecturerScopusCandidate.lecturer_id.in_(scope_ids),
                   LecturerScopusCandidate.status == "PENDING")
            .order_by(ScopusAuthor.scopus_id)
        ).all():
            pending[lid].append(sid)
            every_id.add(sid)
    every_id.update(i.scopus_id for r in merge_rows for i in r.ids)
    status = _id_statuses(db, every_id)
    linked_map = _approved_identity_map(db, scope_ids)

    def id_view(sid: str) -> dict:
        s = status[sid]
        owners = {p["lecturer_id"] for p in s.approved_profiles}
        conflict = any(c["status"] == "PENDING" and owners - {c["lecturer_id"]}
                       for c in s.review_candidates)
        return {"scopus_id": sid, "publication_count": s.publication_count,
                "preferred_name": s.preferred_name, "in_data": s.in_data,
                "approved_for": s.approved_for, "pending_for": s.pending_for,
                "approved_profiles": s.approved_profiles,
                "review_candidates": s.review_candidates,
                "has_identity_conflict": conflict}

    reports = {r.lecturer_id: r for r in merge_rows}
    result_people = []
    for e, lec, how, ours in people:
        given, mine = set(e.scopus_ids), set(ours)
        new_found = sorted(mine - given, key=lambda s: (-status[s].publication_count, s))
        missing = [sid for sid in e.scopus_ids if sid not in mine]
        report = reports.get(lec.id) if lec else None
        confirmed = report.confirmed_primary_scopus_id if report else None
        merged = sorted(mine | given, key=lambda s: (
            s != confirmed, -status[s].publication_count, s))
        if lec is None:
            verdict = "Chưa khớp được hồ sơ giảng viên"
        elif new_found and missing:
            verdict = "Có ID mới và có ID chưa liên kết"
        elif new_found:
            verdict = "Hệ thống tìm thêm ID mới"
        elif missing:
            verdict = "Có ID trong danh sách chưa liên kết"
        else:
            verdict = "Khớp"
        result_people.append({
            "name": e.raw_name, "email": e.email,
            "lecturer": ({"id": str(lec.id), "full_name": lec.full_name, "email": lec.email,
                          "is_active": lec.is_active} if lec else None),
            "matched_by": how, "verdict": verdict,
            **_id_rows(lec.id if lec else None, e.scopus_ids, e.listed_counts,
                       linked_map.get(lec.id, {}) if lec else {}, report, status),
            "matched_ids": [id_view(s) for s in e.scopus_ids if s in mine],
            "new_ids": [id_view(s) for s in new_found],
            "unlinked_ids": [id_view(s) for s in missing],
            "pending_ids": [id_view(s) for s in pending.get(lec.id, [])] if lec else [],
            "merge_report": row_view(reports[lec.id]) if lec and lec.id in reports else None,
            "review_note": "; ".join(filter(None, [
                "Danh sách đối chiếu nội bộ, không phải yêu cầu gộp đã chốt",
                "Có ID nguồn chưa được duyệt cho hồ sơ này" if missing else "",
                ("Ứng viên chưa xác minh: " + ", ".join(pending[lec.id]))
                if lec and pending.get(lec.id) else "",
                reports[lec.id].note if lec and lec.id in reports
                else "Chưa có nhóm từ 2 ID đã duyệt đang công tác",
            ])),
            "line": (lec.full_name if lec else e.raw_name) + " "
                    + " ".join(f"{s} ({status[s].publication_count})" for s in merged),
        })
    result_lookups = []
    for e in lookups:
        for sid in e.scopus_ids:
            v = id_view(sid)
            if v["approved_for"]:
                verdict = "Hệ thống đã liên kết (đã duyệt)"
            elif v["pending_for"]:
                verdict = "Đang chờ duyệt trong hệ thống"
            elif v["in_data"]:
                verdict = "Có trong dữ liệu, chưa gắn giảng viên"
            else:
                verdict = "Không có trong dữ liệu đã nhập"
            result_lookups.append({"name": e.raw_name, **v, "verdict": verdict})
    # Lecturers the system knows have 2+ approved IDs but the list does not mention at all:
    # new merge requests (Scopus keeps creating IDs, e.g. from new conference papers).
    listed = {lec.id for _e, lec, _how, _ours in people if lec is not None}
    system_only = [{
        **row_view(r),
        "lecturer": {"id": str(r.lecturer_id), "full_name": r.full_name, "email": r.email,
                     "faculty": r.faculty},
        "verdict": SYSTEM_ONLY_VERDICT,
        **_id_rows(r.lecturer_id, [], {}, linked_map.get(r.lecturer_id, {}), r, status),
    } for r in merge_rows if r.lecturer_id not in listed]
    count: dict[str, int] = defaultdict(int)
    for item in [*result_people, *result_lookups, *system_only]:
        count[item["verdict"]] += 1
    context = [id_view(sid) for sid in sorted(every_id)]
    return {
        "people": result_people, "scopus_ids": result_lookups, "system_only": system_only,
        "summary": dict(count), "parsed_lines": len(entries),
        "scope_counts": {
            "reference_people": len(result_people), "system_only": len(system_only),
            "compared_people": len(result_people) + len(system_only),
            "inactive_reference": sum(bool(p["lecturer"] and not p["lecturer"]["is_active"])
                                      for p in result_people),
            "unresolved_reference": sum(p["lecturer"] is None for p in result_people),
            "active_merge_groups": len(merge_rows),
            "ready_groups": sum(r.ready_for_scopus for r in merge_rows),
            "needs_review_groups": sum(not r.ready_for_scopus for r in merge_rows),
        },
        "id_context": context,
        # External IDs are claims, never submission-ready links. Carry the context when copied.
        "text_scope": "INTERNAL_REVIEW",
        "text": "# DANH SÁCH RÀ SOÁT NỘI BỘ — KHÔNG DÙNG GỬI SCOPUS\n"
        + "".join(f"# {p['verdict']}; {p['review_note']}\n{p['line']}\n"
                  for p in result_people)
        + "".join(f"# {x['verdict']}; {x['note'] or 'ID chính đã xác nhận'}\n{x['line']}\n"
                  for x in system_only)
        + "".join(f"# {x['name']} {x['scopus_id']}: {x['verdict']}\n"
                  for x in result_lookups)
        + "".join(
            f"# ID {x['scopus_id']}: đã duyệt: {', '.join(x['approved_for']) or '-'}; "
            f"ứng viên chưa xác minh: {', '.join(x['pending_for']) or '-'}"
            + ("; CẦN RÀ SOÁT XUNG ĐỘT, chưa kết luận sai người hoặc cần tách ID"
               if x["has_identity_conflict"] else "") + "\n"
            for x in context if x["pending_for"] or x["has_identity_conflict"]),
    }
