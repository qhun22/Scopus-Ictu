"""Read-only tools the model may call. Every tool reuses an existing application service and
returns a small, role-safe dict. There is deliberately no tool that writes or approves.
Lecturer ids, institutional emails and profile links are only returned to ADMIN, who can
already access those fields on the lecturer management page."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import func, or_, select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.models.governance import User
from app.models.master_lecturer import Lecturer
from app.services.chatbot import admin_tools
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
                "diagnostics": {
                    "type": "boolean",
                    "description": "ADMIN: đọc hồ sơ nguồn và trạng thái tài khoản liên kết.",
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
        "description": (
            "Chi tiết một công bố theo mã EID Scopus (dạng 2-s2.0-...). "
            "ADMIN đặt diagnostics=true để đọc nguồn CSV và tổng hợp đơn vị. Thêm scopus_id "
            "để xem vị trí tác giả, nguồn đối chiếu đơn vị và lý do chưa giải quyết."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "eid": {"type": "string"},
                "diagnostics": {"type": "boolean"},
                "scopus_id": {"type": "string"},
            },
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
        "name": "get_review_candidates",
        "description": (
            "CHỈ quản trị viên và người duyệt: tra các đề xuất đối sánh (cặp giảng viên ICTU - "
            "tác giả Scopus) theo tên hoặc email giảng viên, hoặc tên / Scopus ID của tác giả. "
            "Trả về trạng thái, mức phù hợp và lý do, số căn cứ tên và công bố trùng, số bài của "
            "tác giả Scopus có ghi đơn vị ICTU, giảng viên có bao nhiêu đề xuất khác, tác giả có "
            "đang được đề xuất cho nhiều giảng viên không, có bắt buộc nhập lý do không, vài công "
            "bố của tác giả Scopus và các ID Scopus giảng viên đã được duyệt. Dùng để PHÂN TÍCH "
            "và tư vấn khi người duyệt cân nhắc một đề xuất; công cụ chỉ đọc, không duyệt. "
            "Với quản trị viên, dùng candidate_id tìm được để gọi get_review_evidence."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "tên/email giảng viên hoặc tên/Scopus ID tác giả",
                },
                "status": {
                    "type": "string",
                    "description": "PENDING (mặc định), ACCEPTED, REJECTED hoặc SUPERSEDED",
                },
            },
            "required": ["query"],
        },
    },
    {
        "name": "get_review_evidence",
        "description": (
            "ADMIN: đọc chi tiết MỘT cặp đề xuất dựa trên candidate_id từ get_review_candidates. "
            "Trả quy tắc và chuỗi tên đã khớp, biến thể thuộc ID tác giả đang xét, bài THỰC SỰ "
            "dùng làm căn cứ, DOI, EID, vị trí tác giả, đồng tác giả, nguồn ICTU/CSV, "
            "ngày và phiên bản quy tắc của đề xuất. Bắt buộc dùng trước khi giải thích một ca "
            "nhầm đồng tác giả, lệch tên, xuất xứ căn cứ hoặc còn tồn từ lượt cũ."
        ),
        "parameters": {
            "type": "object",
            "properties": {"candidate_id": {"type": "string"}},
            "required": ["candidate_id"],
        },
    },
    {
        "name": "get_admin_workflow",
        "description": (
            "ADMIN: đọc trạng thái thực tế để chẩn đoán lỗi hoặc chênh lệch trong hệ thống. "
            "imports: đợt JSON và CSV, xác nhận, lỗi theo dòng, trùng tệp, số thay đổi và trạng "
            "thái chuẩn hóa/bóc tách. affiliations: tiến độ lượt thu thập, lỗi, tiếp tục, "
            "lượt áp dụng và độ phủ. matching: phiên bản hiện có, lượt đối sánh hoàn tất gần "
            "nhất, số cặp cũ còn chờ. audit: các sự kiện theo mã hành động hay ID đối tượng. "
            "feedback: thống kê hoặc tình trạng một báo lỗi. Công cụ chỉ đọc."
        ),
        "parameters": {
            "type": "object",
            "properties": {
                "section": {
                    "type": "string",
                    "enum": ["imports", "affiliations", "matching", "audit", "feedback"],
                },
                "record_id": {
                    "type": "string",
                    "description": "UUID nếu người dùng chỉ định một đợt, đối tượng hoặc báo lỗi",
                },
                "query": {
                    "type": "string",
                    "description": "Tên tệp (imports) hoặc mã hành động chính xác (audit)",
                },
            },
            "required": ["section"],
        },
    },
    {
        "name": "search_guide",
        "description": (
            "Tra tài liệu của hệ thống: từng trang/menu (tên, đường dẫn, dùng để làm gì) và "
            "hướng dẫn sử dụng (nhập dữ liệu, duyệt đối sánh, vai trò, quy trình...). Dùng cho "
            "câu hỏi 'X là gì / ở đâu / dùng để làm gì / làm thế nào'. Với ADMIN, tra thêm "
            "mã lỗi, nguyên nhân nghiệp vụ, điều kiện và cách xử lý theo triệu chứng."
        ),
        "parameters": {
            "type": "object",
            "properties": {"query": {"type": "string"}},
            "required": ["query"],
        },
    },
]


_ROLE_ONLY = {
    "get_system_summary": {"ADMIN"},
    "get_review_candidates": {"ADMIN", "REVIEWER"},
    "get_review_evidence": {"ADMIN"},
    "get_admin_workflow": {"ADMIN"},
}

# Reason codes of candidate_fit.assess_fit, in the words a reviewer reads on the review page.
_FIT_REASON_VI = {
    "PUBLICATION_SUPPORT": "Có công bố trùng với công bố đã biết của giảng viên",
    "ICTU_AFFILIATION": "Tác giả Scopus có bài ghi đơn vị ICTU",
    "NAME_MATCH": "Tên khớp theo quy tắc chuẩn hóa",
    "NAME_ONLY": "Chỉ trùng tên, chưa có căn cứ khác",
    "SHARED_ID": "Tác giả Scopus này đang được đề xuất cho nhiều giảng viên",
    "MULTIPLE_IDS_FOR_LECTURER": "Giảng viên này có nhiều đề xuất cùng lúc",
}
_FIT_LEVEL_VI = {"HIGH": "cao", "MEDIUM": "vừa", "LOW": "thấp", "INSUFFICIENT": "chưa đủ căn cứ"}


def _review_candidates(ctx: ToolContext, query: str, status: str) -> dict[str, Any]:
    """The same rows and fit the review page shows (reuses its query), plus context to judge."""

    if ctx.role not in {"ADMIN", "REVIEWER"}:
        return {"error": "Chỉ quản trị viên và người duyệt xem được đề xuất đối sánh."}
    from app.api.v1.endpoints.reviews import list_review_candidates  # local: avoid import cycle
    from app.models.identity import LecturerScopusIdentity
    from app.models.publication import ScopusAuthor

    status = status if status in {"PENDING", "ACCEPTED", "REJECTED", "SUPERSEDED"} else "PENDING"
    page = list_review_candidates(
        ctx.user, ctx.db, status=status, evidence_category=None, ambiguity=None,
        q=query[:120], page=1, page_size=8,
    )
    items = []
    for it in page.items:
        approved = ctx.db.scalars(
            select(ScopusAuthor.scopus_id)
            .join(
                LecturerScopusIdentity,
                LecturerScopusIdentity.scopus_author_id == ScopusAuthor.id,
            )
            .where(
                LecturerScopusIdentity.lecturer_id == it.lecturer.id,
                LecturerScopusIdentity.status == "APPROVED",
            )
        ).all()
        pubs = list_publications(ctx.db, page=1, page_size=3, scopus_id=it.scopus_author.scopus_id)
        reasons = list(it.fit.reasons) if it.fit else []
        lec = ctx.db.get(Lecturer, it.lecturer.id)
        items.append({
            **({"candidate_id": str(it.candidate_id)} if ctx.role == "ADMIN" else {}),
            "lecturer": {
                "full_name": it.lecturer.full_name, "email": it.lecturer.email,
                "xung_ho": xung_ho(getattr(lec, "gender", None) if lec else None),
                "academic_degree": it.lecturer.academic_degree,
                "orcid": lec.orcid if lec else None,
                "specialization": lec.specialization if lec else None,
                "department": it.lecturer.department, "faculty": it.lecturer.faculty,
            },
            "scopus_author": {"name": it.scopus_author.preferred_name,
                              "scopus_id": it.scopus_author.scopus_id},
            "status": it.candidate_status,
            "fit_level": _FIT_LEVEL_VI.get(it.fit.level, it.fit.level) if it.fit else None,
            "fit_reasons": [_FIT_REASON_VI.get(r, r) for r in reasons],
            "ictu_affiliation_papers": it.fit.ictu_affiliation_papers if it.fit else 0,
            "name_evidence_count": it.name_evidence_count,
            "matching_publications": it.publication_support_count,
            "other_proposals_for_this_lecturer": max(it.candidate_count_for_lecturer - 1, 0),
            # Excludes this lecturer: "đề xuất cho N giảng viên khác" must be literally true.
            "other_lecturers_proposed_for_this_author": max(
                it.candidate_count_for_scopus_author - 1, 0
            ),
            "reason_required_to_accept": bool(
                it.publication_support_count == 0 or it.is_shared_scopus_author or it.is_ambiguous
            ),
            "lecturer_approved_scopus_ids": list(approved),
            "author_publications_total": pubs.total,
            "author_sample_publications": [
                {"title": p.title, "year": p.year, "source_title": p.source_title}
                for p in pubs.items
            ],
        })
    return {
        "status": status,
        "total_matching": page.total,
        "candidates": items,
        "review_page": "/reviews",
        "note": "Chỉ là căn cứ để tham khảo; quyết định chấp nhận hay từ chối thuộc người duyệt.",
    }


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
            active = ctx.db.scalar(
                select(func.count()).select_from(Lecturer).where(Lecturer.is_active.is_(True))
            ) or 0
            no_email = ctx.db.scalar(
                select(func.count()).select_from(Lecturer).where(
                    (Lecturer.email.is_(None)) | (func.trim(Lecturer.email) == "")
                )
            ) or 0
            data["lecturer_profiles"] = {
                "total_profiles": summary.total_lecturers,
                "active_profiles": active,
                "inactive_profiles": summary.total_lecturers - active,
                "profiles_without_email": no_email,
                "note": (
                    "Hồ sơ không có email vì nguồn (trang giảng viên của trường) không ghi email; "
                    "chưa có email thì chưa đăng nhập Google và chưa đối chiếu theo email được."
                ),
            }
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


def xung_ho(gender: str | None) -> str:
    """How the assistant addresses a lecturer: from the recorded gender only, never the name."""

    return {"Nam": "thầy", "Nữ": "cô"}.get((gender or "").strip(), "thầy/cô")


def _profile_rows(ctx: ToolContext, rows: list[Lecturer]) -> list[dict[str, Any]]:
    merged = merged_into_by_lecturer(ctx.db, [row.id for row in rows if not row.is_active])
    profiles = []
    for row in rows:
        profile = {
            "full_name": row.full_name, "email": row.email, "orcid": row.orcid,
            "staff_code": row.staff_code, "department": row.department, "faculty": row.faculty,
            "xung_ho": xung_ho(getattr(row, "gender", None)),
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


def _reviewer_may_see_email(row: Lecturer) -> bool:
    """A reviewer gets a lecturer's e-mail only where the review pages already show it.

    /reviews/lecturers-without-candidates lists active profiles (with e-mail) and the queue
    shows the lecturers of each candidate; an inactive profile's e-mail is not part of that.
    The stored e-mail is not typed (work or personal), so only the institutional domain
    counts as a work address; any other address stays with ADMIN.
    """

    domain = settings.google_allowed_email_domain.strip().lower().lstrip("@")
    email = (row.email or "").strip().lower()
    return bool(row.is_active and domain and email.endswith(f"@{domain}"))


def _admin_lecturers(
    ctx: ToolContext, q: str, limit: int, *, include_publications: bool = False,
    diagnostics: bool = False,
) -> dict[str, Any]:
    """Staff projection of lecturer profiles (with e-mail, which tells namesakes apart).

    Reviewers see the same e-mails on the review page, but not the ADMIN-only /lecturers page,
    so their rows carry no links to it.
    """

    if ctx.role not in {"ADMIN", "REVIEWER"}:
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
    if ctx.role != "ADMIN":
        for row, profile in zip(rows, profiles, strict=True):
            profile.pop("detail_path", None)
            profile.pop("staff_code", None)
            if not _reviewer_may_see_email(row):
                profile.pop("email", None)
            if profile.get("merged_into"):
                profile["merged_into"].pop("detail_path", None)
                profile["merged_into"].pop("email", None)
        include_publications = False
    elif diagnostics:
        for row, profile in zip(rows, profiles, strict=True):
            profile.update(admin_tools.lecturer_context(ctx.db, row))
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
        if name in {"get_review_evidence", "get_admin_workflow"}:
            if ctx.role != "ADMIN":
                return {"error": "Chỉ quản trị viên được dùng công cụ này."}
            raw_id = args.get("candidate_id" if name == "get_review_evidence" else "record_id")
            try:
                record_id = UUID(str(raw_id)) if raw_id else None
            except ValueError:
                return {"error": "Mã bản ghi không hợp lệ."}
            if name == "get_review_evidence":
                if record_id is None:
                    return {"error": "Cần mã đề xuất từ kết quả tra hàng chờ."}
                return admin_tools.review_evidence(ctx.db, ctx.user, record_id)
            return admin_tools.workflow(
                ctx.db, str(args.get("section", "")), record_id, str(args.get("query") or "")[:160],
            )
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
                # Same public academic profile the /search page shows to everyone.
                data["lecturers"] = [
                    {
                        "full_name": x.full_name, "orcid": x.orcid, "department": x.department,
                        "faculty": x.faculty, "scopus_ids": x.scopus_ids,
                    }
                    for x in result.lecturers
                ]
            else:
                data.update(_admin_lecturers(
                    ctx, q, limit, include_publications=args.get("include_publications") is True,
                    diagnostics=args.get("diagnostics") is True,
                ))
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
            result = {
                "eid": detail.eid, "title": detail.title, "year": detail.year, "doi": detail.doi,
                "source_title": detail.source_title, "cited_by_count": detail.cited_by_count,
                "document_type": detail.document_type,
                "open_access_status": detail.open_access_status,
                "authors": [
                    {"name": a.preferred_name, "scopus_id": a.scopus_id}
                    for a in detail.authors[:30]
                ],
            }
            if ctx.role == "ADMIN" and args.get("diagnostics") is True:
                scopus_id = str(args.get("scopus_id") or "")
                result.update(admin_tools.publication_context(detail, scopus_id))
            return result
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
        if name == "get_review_candidates":
            q = str(args.get("query", "")).strip()
            if len(q) < 2:
                return {"error": "Hãy nêu tên/email giảng viên hoặc Scopus ID cần xem."}
            return _review_candidates(ctx, q, str(args.get("status") or "PENDING").upper())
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
