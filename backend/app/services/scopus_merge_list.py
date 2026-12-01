"""List of lecturers with several approved Scopus author IDs, to ask Scopus to merge them.

A merge request to Scopus is one line per person, e.g.
``Đặng Quang Á 36852696600 (5) 55331947800 (2)``: the ID with the most publications is the one
to keep and is written first. This module only reads; it never merges or changes any link.
"""

from __future__ import annotations

import csv
import io
import re
import uuid
from collections import defaultdict
from dataclasses import dataclass, field

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.candidate import LecturerScopusCandidate
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import PublicationAuthor, ScopusAuthor
from app.services.primary_scopus_identity import explicit_primary
from app.services.publication_exclusions import not_excluded
from app.services.text_folding import fold_text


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
    ids: list[MergeId]                       # keep-ID first, then by publications
    keep_scopus_id: str
    chosen_primary_scopus_id: str | None     # set by a reviewer; may differ from keep_scopus_id
    pending_scopus_ids: list[str] = field(default_factory=list)  # proposed, not yet approved

    @property
    def total_publications(self) -> int:
        return sum(i.publication_count for i in self.ids)

    @property
    def line(self) -> str:
        ids = " ".join(f"{i.scopus_id} ({i.publication_count})" for i in self.ids)
        return f"{self.full_name} {ids}"

    @property
    def note(self) -> str:
        notes = []
        if self.chosen_primary_scopus_id and self.chosen_primary_scopus_id != self.keep_scopus_id:
            notes.append(
                f"ID chính đã chọn ({self.chosen_primary_scopus_id}) khác ID nhiều bài nhất "
                f"({self.keep_scopus_id})")
        empty = [i.scopus_id for i in self.ids if i.publication_count == 0]
        if empty:
            notes.append("ID chưa có bài trong dữ liệu đã nhập (số bài chưa kiểm được): "
                         + ", ".join(empty))
        if self.pending_scopus_ids:
            notes.append("Còn ID chờ duyệt: " + ", ".join(self.pending_scopus_ids))
        if len({i.publication_count for i in self.ids}) == 1 and len(self.ids) > 1:
            notes.append("Các ID có số bài bằng nhau, cần chọn tay")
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
        .outerjoin(PublicationAuthor,
                   PublicationAuthor.scopus_author_id == LecturerScopusIdentity.scopus_author_id)
        .where(LecturerScopusIdentity.status == "APPROVED", Lecturer.is_active.is_(True),
               (PublicationAuthor.publication_id.is_(None))
               | not_excluded(LecturerScopusIdentity.lecturer_id, PublicationAuthor.publication_id))
        .group_by(LecturerScopusIdentity.lecturer_id, LecturerScopusIdentity.id,
                  ScopusAuthor.scopus_id)
    ).all()
    by_lecturer: dict[uuid.UUID, dict[uuid.UUID, MergeId]] = defaultdict(dict)
    for lecturer_id, identity_id, scopus_id, count in count_rows:
        by_lecturer[lecturer_id][identity_id] = MergeId(scopus_id, int(count))
    multi = {lid: ids for lid, ids in by_lecturer.items() if len(ids) >= 2}
    if not multi:
        return []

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
        ))
    rows.sort(key=lambda r: (-len(r.ids), r.full_name))
    return rows


def to_text(rows: list[MergeRow]) -> str:
    """One line per lecturer, exactly the form sent to Scopus."""

    return "\n".join(r.line for r in rows) + ("\n" if rows else "")


def _cell(value: object) -> object:
    """Spreadsheet-safe cell: text starting with = + - @ is prefixed so Excel does not run it."""

    if isinstance(value, str) and value[:1] in ("=", "+", "-", "@"):
        return "'" + value
    return value


def to_csv(rows: list[MergeRow]) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["STT", "Họ tên", "Email", "Đơn vị", "Số ID", "ID giữ lại (nhiều bài nhất)",
                "ID chính đã chọn", "Các ID (số bài)", "Tổng số bài", "Dòng gửi Scopus", "Ghi chú"])
    for n, r in enumerate(rows, 1):
        w.writerow([_cell(v) for v in [
                    n, r.full_name, r.email or "", r.faculty or "", len(r.ids), r.keep_scopus_id,
                    r.chosen_primary_scopus_id or "",
                    "; ".join(f"{i.scopus_id} ({i.publication_count})" for i in r.ids),
                    r.total_publications, r.line, r.note]])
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


def parse_list(text: str) -> list[ListEntry]:
    """Accepts the merge lines ("Name ID (n) ID (n)"), a table copied from the web page
    (tab-separated, one ID per line under the person), or "Scopus name<TAB>ID<TAB>papers"."""

    entries: list[ListEntry] = []
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        ids = _SCOPUS_ID_RE.findall(line)
        email = _EMAIL_RE.search(line)
        letters = _NON_LETTER_RE.sub("", _EMAIL_RE.sub("", line))
        if not letters:
            if ids and entries:          # continuation line: more IDs of the previous person
                entries[-1].scopus_ids += [i for i in ids if i not in entries[-1].scopus_ids]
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
        for aid, lec in db.execute(
            select(LecturerScopusCandidate.scopus_author_id, Lecturer)
            .join(Lecturer, Lecturer.id == LecturerScopusCandidate.lecturer_id)
            .where(LecturerScopusCandidate.status == "PENDING",
                   LecturerScopusCandidate.scopus_author_id.in_(by_author))
        ).all():
            by_author[aid].pending_for.append(_who(lec))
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
    status = _id_statuses(db, every_id)

    def id_view(sid: str) -> dict:
        s = status[sid]
        return {"scopus_id": sid, "publication_count": s.publication_count,
                "preferred_name": s.preferred_name, "in_data": s.in_data,
                "approved_for": s.approved_for, "pending_for": s.pending_for}

    result_people = []
    for e, lec, how, ours in people:
        given, mine = set(e.scopus_ids), set(ours)
        new_found = sorted(mine - given, key=lambda s: (-status[s].publication_count, s))
        missing = [sid for sid in e.scopus_ids if sid not in mine]
        merged = sorted(mine | given, key=lambda s: (-status[s].publication_count, s))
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
            "matched_ids": [id_view(s) for s in e.scopus_ids if s in mine],
            "new_ids": [id_view(s) for s in new_found],
            "unlinked_ids": [id_view(s) for s in missing],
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
        "lecturer": {"id": str(r.lecturer_id), "full_name": r.full_name, "email": r.email,
                     "faculty": r.faculty},
        "ids": [{"scopus_id": i.scopus_id, "publication_count": i.publication_count}
                for i in r.ids],
        "keep_scopus_id": r.keep_scopus_id,
        "chosen_primary_scopus_id": r.chosen_primary_scopus_id,
        "line": r.line, "note": r.note, "verdict": SYSTEM_ONLY_VERDICT,
    } for r in build_merge_list(db) if r.lecturer_id not in listed]
    count: dict[str, int] = defaultdict(int)
    for item in [*result_people, *result_lookups, *system_only]:
        count[item["verdict"]] += 1
    return {
        "people": result_people, "scopus_ids": result_lookups, "system_only": system_only,
        "summary": dict(count), "parsed_lines": len(entries),
        # Enriched list to send back: listed people (with the extra IDs found) + new ones.
        "text": "".join(p["line"] + "\n" for p in result_people if p["lecturer"])
        + "".join(x["line"] + "\n" for x in system_only),
    }
