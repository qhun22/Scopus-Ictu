"""Read-only tools the model may call. Every tool reuses an existing application service and
returns a small, role-safe dict. There is deliberately no tool that writes or approves.
Lecturer ids, institutional emails and profile links are only returned to ADMIN, who can
already access those fields on the lecturer management page."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.models.governance import User
from app.models.master_lecturer import Lecturer
from app.services.chatbot.knowledge import restriction_for, search_guide
from app.services.dashboard_queries import get_dashboard_charts, get_dashboard_summary
from app.services.lecturer_merge import merged_into_by_lecturer
from app.services.lecturer_scopus_projection import LecturerScopusProjectionService
from app.services.publication_queries import get_publication_detail, list_publications
from app.services.search_queries import global_search
from app.services.text_folding import fold_text, folded

MAX_ROWS = 10


@dataclass(frozen=True, slots=True)
class ToolContext:
    db: Session
    user: User | None
    locale: str

    @property
    def role(self) -> str:
        return self.user.role if self.user else "GUEST"


# Provider-neutral declarations (JSON Schema); each provider adapter reshapes them.
TOOL_SPECS: list[dict[str, Any]] = [
    {
        "name": "get_my_account",
        "description": (
            "Thông tin tài khoản của CHÍNH người đang hỏi: đã đăng nhập chưa, vai trò "
            "(quản trị viên / người duyệt / giảng viên), tên, email, và nếu là giảng viên thì "
            "hồ sơ giảng viên liên kết (chức vụ, đơn vị). Dùng cho câu 'tôi là ai / vai trò "
            "của tôi / tôi có phải quản trị viên không'."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "search_catalog",
        "description": (
            "Tìm theo từ khóa trong công bố Scopus và tác giả Scopus của hệ thống "
            "(giảng viên chỉ có với người duyệt/quản trị). Dùng khi người dùng hỏi về một tên, "
            "tiêu đề hoặc từ khóa cụ thể, email hoặc ORCID của giảng viên. Quản trị viên "
            "nhận đủ hồ sơ kể cả ngừng sử dụng, email, ORCID, thông tin gộp từ nhật ký và "
            "detail_path để mở đúng hồ sơ. Không coi trạng thái hồ sơ là trạng thái đăng nhập."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "q": {"type": "string", "description": "Từ khóa, tối thiểu 2 ký tự."},
                "limit": {"type": "integer", "description": "Số kết quả mỗi nhóm, tối đa 10."},
                "include_publications": {
                    "type": "boolean",
                    "description": (
                        "Khi hỏi DOI của giảng viên, lấy công bố qua liên kết Scopus đã duyệt."
                    ),
                },
            },
            "required": ["q"],
        },
    },
    {
        "name": "list_publications",
        "description": (
            "Liệt kê công bố có lọc theo năm, loại tài liệu, tên tác giả, từ khóa tiêu đề, "
            "hoặc công bố thiếu DOI. Trả kèm tổng số công bố khớp bộ lọc."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "q": {"type": "string"},
                "year": {"type": "integer"},
                "document_type": {
                    "type": "string",
                    "description": "Ví dụ Article, Conference Paper.",
                },
                "author_name": {"type": "string"},
                "missing_doi": {"type": "boolean"},
                "limit": {"type": "integer", "description": "Tối đa 10."},
            },
        },
    },
    {
        "name": "get_publication",
        "description": "Chi tiết một công bố theo mã EID Scopus (dạng 2-s2.0-...).",
        "parameters": {
            "type": "object",
            "properties": {"eid": {"type": "string"}},
            "required": ["eid"],
        },
    },
    {
        "name": "get_system_summary",
        "description": (
            "Số liệu tổng quan của hệ thống (số công bố, tác giả, giảng viên, "
            "số đề xuất chờ duyệt). "
            "Chỉ quản trị viên được dùng."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "get_statistics",
        "description": (
            "Số liệu đếm của hệ thống, tự giới hạn theo vai trò người hỏi: mọi người thấy số "
            "công bố, số tác giả Scopus, công bố theo năm và theo loại tài liệu; người duyệt và "
            "quản trị viên thấy thêm số giảng viên, số đề xuất chờ duyệt, số liên kết đã duyệt; "
            "quản trị viên thấy thêm đợt nhập gần nhất và độ phủ đơn vị tác giả. Dùng cho mọi câu "
            "'có bao nhiêu / tổng số / thống kê'. Trường nằm trong restricted_fields là trường "
            "người hỏi không được xem."
        ),
        "parameters": {
            "type": "object",
            "properties": {"focus": {
                "type": "string",
                "description": (
                    "lecturers: số hồ sơ/tài khoản; lecturer_status: giải thích hồ sơ "
                    "ngừng sử dụng, gộp và số chênh lệch."
                ),
            }},
        },
    },
    {
        "name": "get_my_scopus",
        "description": (
            "Các ID Scopus đã được duyệt cho CHÍNH người hỏi (chỉ giảng viên có), tổng số "
            "công bố, số trích dẫn, công bố theo năm và vài công bố mới nhất của họ."
        ),
        "parameters": {"type": "object", "properties": {}},
    },
    {
        "name": "search_guide",
        "description": (
            "Tra tài liệu của hệ thống: từng trang/menu (tên, đường dẫn, dùng để làm gì) và "
            "hướng dẫn sử dụng (nhập dữ liệu, duyệt đối sánh, vai trò, quy trình...). Dùng cho "
            "câu hỏi 'X là gì / ở đâu / dùng để làm gì / làm thế nào'."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
]


_ROLE_ONLY = {"get_system_summary": {"ADMIN"}}


def specs_for(role: str) -> list[dict[str, Any]]:
    return [s for s in TOOL_SPECS if role in _ROLE_ONLY.get(s["name"], {role})]


def _clamp(value: Any, default: int = 5) -> int:
    try:
        return max(1, min(int(value), MAX_ROWS))
    except (TypeError, ValueError):
        return default


ROLE_LABELS_VI = {"ADMIN": "Quản trị viên", "REVIEWER": "Người duyệt", "LECTURER": "Giảng viên"}


def _my_account(ctx: ToolContext) -> dict[str, Any]:
    """Only the caller's own session; never another user's account."""

    if ctx.user is None:
        return {"logged_in": False}
    data: dict[str, Any] = {
        "logged_in": True,
        "role": ctx.user.role,
        "role_label": ROLE_LABELS_VI.get(ctx.user.role, ctx.user.role),
        "display_name": getattr(ctx.user, "display_name", None),
        "email": getattr(ctx.user, "email", None),
    }
    lecturer_id = getattr(ctx.user, "lecturer_id", None)
    if lecturer_id and ctx.db is not None:
        lecturer = ctx.db.get(Lecturer, lecturer_id)
        if lecturer is not None:
            data["lecturer_profile"] = {
                "full_name": lecturer.full_name,
                "position": lecturer.position,
                "faculty": lecturer.faculty,
                "department": lecturer.department,
            }
    return data


def _statistics(ctx: ToolContext, focus: str = "overview") -> dict[str, Any]:
    summary = get_dashboard_summary(ctx.db)
    charts = get_dashboard_charts(ctx.db)
    data: dict[str, Any] = {
        "total_publications": summary.total_publications,
        "total_scopus_authors": summary.total_scopus_authors,
        "publications_by_year": {str(i.year): i.count for i in charts.publications_by_year},
        "publications_by_document_type": {
            i.document_type: i.count for i in charts.publications_by_document_type
        },
    }
    restricted: list[str] = []
    if ctx.role in {"ADMIN", "REVIEWER"}:
        data.update(
            total_lecturers=summary.total_lecturers,
            retained_lecturer_profiles=summary.active_lecturers,
            disabled_lecturer_profiles=summary.total_lecturers - summary.active_lecturers,
            pending_review_count=summary.pending_review_count,
            approved_identity_links=summary.identity_counts.get("APPROVED", 0),
        )
    else:
        restricted += ["total_lecturers", "pending_review_count", "approved_identity_links"]
    if ctx.role == "ADMIN":
        if focus in {"lecturers", "lecturer_status", "overview"}:
            linked = ctx.db.scalar(
                select(func.count()).select_from(User).where(User.lecturer_id.is_not(None))
            )
            locked = ctx.db.scalar(
                select(func.count()).select_from(User).where(
                    User.lecturer_id.is_not(None), User.is_active.is_(False),
                )
            )
            data["lecturer_accounts"] = {
                "linked_profiles": linked,
                "unlinked_profiles": summary.total_lecturers - linked,
                "locked_accounts": locked,
            }
        if focus == "lecturer_status":
            rows = ctx.db.scalars(
                select(Lecturer).where(Lecturer.is_active.is_(False))
                .order_by(Lecturer.full_name_normalized, Lecturer.id).limit(MAX_ROWS)
            ).all()
            data["disabled_profiles"] = _profile_rows(ctx, rows)
        latest = summary.latest_scopus_import
        coverage = charts.affiliation_coverage
        data.update(
            approved_ictu_publications=summary.approved_ictu_publications,
            latest_scopus_import=(
                {
                    "file_name": latest.file_name,
                    "status": str(latest.status),
                    "total_records": latest.total_records,
                    "valid_records": latest.valid_records,
                    "invalid_records": latest.invalid_records,
                }
                if latest
                else None
            ),
            author_positions_with_affiliation=coverage.positions_with_affiliation,
            author_positions_without_affiliation=coverage.positions_without_affiliation,
        )
    else:
        restricted += ["latest_scopus_import", "affiliation_coverage"]
    data["restricted_fields"] = restricted
    return data


def _my_scopus(ctx: ToolContext) -> dict[str, Any]:
    if ctx.user is None:
        return {"error": "Bạn chưa đăng nhập. Công bố và liên kết Scopus của riêng mình chỉ "
                         "xem được khi đăng nhập bằng tài khoản giảng viên."}
    if ctx.role != "LECTURER":
        return {"error": "Chỉ tài khoản **Giảng viên** mới có công bố và liên kết Scopus của "
                         "riêng mình. Tài khoản của bạn có vai trò khác."}
    lecturer_id = getattr(ctx.user, "lecturer_id", None)
    if lecturer_id is None:
        return {"error": "Tài khoản của bạn chưa được liên kết với hồ sơ giảng viên."}
    service = LecturerScopusProjectionService(ctx.db)
    identities = service.get_approved_identity_summaries(lecturer_id)
    aggregates = service.get_lecturer_publication_aggregates(lecturer_id)
    page = service.get_lecturer_publications(lecturer_id, page=1, page_size=5)
    return {
        "approved_scopus_ids": [
            {
                "scopus_id": i.scopus_id,
                "name": i.preferred_name,
                "publication_count": i.publication_count,
                "is_primary": i.is_primary,
            }
            for i in identities
        ],
        "total_publications": aggregates.total_publications,
        "citations": aggregates.known_citation_sum,
        "publications_by_year": {
            str(k): v for k, v in aggregates.publication_count_by_year.items()
        },
        "latest_publications": [
            {"title": p.title, "year": p.year, "source_title": p.source_title, "eid": p.eid}
            for p in page.items
        ],
    }


def _profile_rows(ctx: ToolContext, rows: list[Lecturer]) -> list[dict[str, Any]]:
    merged = merged_into_by_lecturer(ctx.db, [row.id for row in rows if not row.is_active])
    profiles = []
    for row in rows:
        profile = {
            "full_name": row.full_name, "email": row.email, "orcid": row.orcid,
            "staff_code": row.staff_code, "department": row.department, "faculty": row.faculty,
            "profile_in_use": row.is_active,
            "detail_path": f"/lecturers?lecturer_id={row.id}",
        }
        target = merged.get(row.id)
        if target:
            profile["merged_into"] = {
                "full_name": target["name"], "email": target["email"],
                "detail_path": f"/lecturers?lecturer_id={target['id']}" if target["id"] else None,
            }
        profiles.append(profile)
    return profiles


def _admin_lecturers(
    ctx: ToolContext, q: str, limit: int, *, include_publications: bool = False,
) -> dict[str, Any]:
    """Private projection for the same ADMIN role that can open /lecturers."""

    if ctx.role != "ADMIN":
        return {}
    escaped = q.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    pattern = f"%{escaped}%"
    filters = (
        or_(
            folded(Lecturer.full_name).like(fold_text(pattern), escape="\\"),
            folded(Lecturer.full_name_normalized).like(fold_text(pattern), escape="\\"),
            Lecturer.staff_code.ilike(pattern, escape="\\"),
            Lecturer.orcid.ilike(pattern, escape="\\"),
            Lecturer.email.ilike(pattern, escape="\\"),
        ),
    )
    total = ctx.db.scalar(select(func.count()).select_from(Lecturer).where(*filters))
    rows = ctx.db.scalars(
        select(Lecturer)
        .where(*filters)
        .order_by(Lecturer.full_name_normalized, Lecturer.email.asc().nullslast(), Lecturer.id)
        .limit(limit)
    ).all()
    profiles = _profile_rows(ctx, rows)
    if include_publications:
        projection = LecturerScopusProjectionService(ctx.db)
        for row, profile in zip(rows, profiles, strict=True):
            page = projection.get_lecturer_publications(row.id, page=1, page_size=3)
            profile["approved_publications_total"] = page.total
            profile["approved_publications"] = [
                {"title": p.title, "doi": p.doi, "eid": p.eid} for p in page.items
            ]
    return {
        "lecturers_total": total,
        "lecturers": profiles,
    }


def run_tool(name: str, args: dict[str, Any], ctx: ToolContext) -> dict[str, Any]:
    """Execute one tool; never raises for bad arguments (the model gets an error object)."""

    try:
        if name == "get_my_account":
            return _my_account(ctx)
        if name == "get_statistics":
            return _statistics(ctx, str(args.get("focus", "overview")))
        if name == "get_my_scopus":
            return _my_scopus(ctx)
        if name == "search_catalog":
            q = str(args.get("q", "")).strip()
            if len(q) < 2:
                return {"error": "Từ khóa quá ngắn."}
            q = q[:255]
            limit = _clamp(args.get("limit"))
            result = global_search(ctx.db, q=q, limit=limit)
            data = {
                "publications": [p.model_dump() for p in result.publications],
                "scopus_authors": [a.model_dump() for a in result.scopus_authors],
            }
            if ctx.role not in {"ADMIN", "REVIEWER"}:
                data["lecturers_hidden"] = True
            elif ctx.role == "ADMIN":
                data.update(_admin_lecturers(
                    ctx, q, limit, include_publications=args.get("include_publications") is True,
                ))
            else:
                data["lecturers"] = [
                    {
                        "full_name": x.full_name, "staff_code": x.staff_code, "orcid": x.orcid,
                        "department": x.department, "faculty": x.faculty,
                    }
                    for x in result.lecturers
                ]
            return data
        if name == "list_publications":
            page = list_publications(
                ctx.db,
                page=1,
                page_size=_clamp(args.get("limit")),
                q=(args.get("q") or None),
                year=args.get("year") if isinstance(args.get("year"), int) else None,
                document_type=(args.get("document_type") or None),
                author_name=(args.get("author_name") or None),
                missing_doi=(
                    args.get("missing_doi") if isinstance(args.get("missing_doi"), bool) else None
                ),
            )
            return {
                "total_matching": page.total,
                "shown": [
                    {
                        "eid": i.eid, "title": i.title, "year": i.year, "doi": i.doi,
                        "source_title": i.source_title, "cited_by_count": i.cited_by_count,
                        "document_type": i.document_type,
                    }
                    for i in page.items
                ],
            }
        if name == "get_publication":
            detail = get_publication_detail(ctx.db, eid=str(args.get("eid", "")).strip())
            if detail is None:
                return {"error": "Không tìm thấy công bố có EID này."}
            return {
                "eid": detail.eid, "title": detail.title, "year": detail.year, "doi": detail.doi,
                "source_title": detail.source_title, "cited_by_count": detail.cited_by_count,
                "document_type": detail.document_type,
                "open_access_status": detail.open_access_status,
                "authors": [
                    {"name": a.preferred_name, "scopus_id": a.scopus_id}
                    for a in detail.authors[:30]
                ],
            }
        if name == "get_system_summary":
            if ctx.role != "ADMIN":
                return {"error": "Chỉ quản trị viên được xem số liệu tổng quan."}
            s = get_dashboard_summary(ctx.db)
            return {
                "total_publications": s.total_publications,
                "total_lecturers": s.total_lecturers,
                "retained_lecturer_profiles": s.active_lecturers,
                "disabled_lecturer_profiles": s.total_lecturers - s.active_lecturers,
                "total_scopus_authors": s.total_scopus_authors,
                "approved_ictu_publications": s.approved_ictu_publications,
                "pending_review_count": s.pending_review_count,
                "identity_counts": {str(k): v for k, v in s.identity_counts.items()},
            }
        if name == "search_guide":
            query = str(args.get("query", ""))
            restricted = restriction_for(query, role=ctx.role, locale=ctx.locale)
            if restricted:
                # Name who may do it (and what the caller may use instead), never what the
                # restricted guide says.
                return {"restricted": True, "asker_role": ctx.role, **restricted}
            # Each section is sent as its matching passage plus the lines after it (about 700
            # characters): complete enough to answer, far smaller than the whole section.
            sections = [
                {"title": s["title"], "path": s.get("path"), "excerpt": s["excerpt"]}
                for s in search_guide(query, role=ctx.role, locale=ctx.locale, limit=3)
            ]
            if not sections:
                return {"error": "Không có mục hướng dẫn phù hợp."}
            return {"sections": sections}
    except Exception:  # a tool failure must never break the conversation
        return {"error": "Không truy vấn được dữ liệu lúc này."}
    return {"error": f"Công cụ không tồn tại: {name}"}
