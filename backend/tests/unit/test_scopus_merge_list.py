"""Synthetic regression cases for merge reporting; no DB used by these test functions.

The repository's conftest isolation guard still applies when pytest collects this file.
"""

from __future__ import annotations

import csv
import io
import uuid
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.services import scopus_merge_list as service

IDS = ["99999000001", "99999000002", "99999000003"]


def row(counts=(5, 4), *, primary=IDS[0], pending=(), distinct=7):
    return service.MergeRow(
        lecturer_id=uuid.UUID(int=1), full_name="Synthetic Lecturer",
        email="merge@example.invalid", faculty=None,
        ids=[service.MergeId(sid, count) for sid, count in zip(IDS, counts, strict=False)],
        keep_scopus_id=IDS[0], chosen_primary_scopus_id=primary,
        pending_scopus_ids=list(pending), distinct_publication_count=distinct,
    )


def csv_row(item):
    return next(csv.DictReader(io.StringIO(service.to_csv([item]).decode("utf-8-sig"))))


def test_distinct_total_is_separate_from_legacy_sum_in_json_and_csv():
    item = row()  # 5+4, with 2 shared canonical publications
    view = service.report_view([item])["items"][0]
    assert view["distinct_publication_count"] == 7
    assert view["publication_count_sum"] == view["total_publications"] == 9
    exported = csv_row(item)
    assert exported["Tổng công bố riêng biệt"] == "7"
    assert exported["Tổng cộng theo ID (có thể trùng)"] == "9"


@pytest.mark.parametrize(("counts", "tie", "suggestion", "no_basis"), [
    ((5, 3, 1), False, IDS[0], False),
    ((5, 5, 1), True, None, False),
    ((5, 5, 5), True, None, False),
    ((5, 3, 3), False, IDS[0], False),
    ((0, 0), True, None, True),
    ((5,), False, IDS[0], False),
])
def test_maximum_ties_and_zero_basis(counts, tie, suggestion, no_basis):
    item = row(counts, primary=None)
    assert item.has_max_publication_tie is tie
    assert item.suggested_primary_scopus_id == suggestion
    assert ("MAX_PUBLICATION_COUNT_TIE" in item.warning_codes) is tie
    assert ("NO_PUBLICATION_BASIS" in item.warning_codes) is no_basis
    assert not item.ready_for_scopus  # a suggestion is never a confirmed choice


def test_confirmed_primary_inside_a_tie_settles_it_but_note_keeps_the_fact():
    item = row((5, 5, 1), primary=IDS[1])
    assert "MAX_PUBLICATION_COUNT_TIE" not in item.warning_codes
    assert item.ready_for_scopus
    assert "Đồng hạng" in item.note
    outside = row((5, 5, 1), primary=IDS[2])  # primary not among the tied IDs
    assert "PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS" in outside.warning_codes
    assert not outside.ready_for_scopus
    assert "MAX_PUBLICATION_COUNT_TIE" in row((5, 5, 1), primary=None).warning_codes


@pytest.mark.parametrize(("counts", "primary", "pending", "warning"), [
    ((5, 4), None, (), "NO_CONFIRMED_PRIMARY"),
    ((5, 4), IDS[1], (), "PRIMARY_DIFFERS_FROM_MOST_PUBLICATIONS"),
    ((0, 0), IDS[0], (), "NO_PUBLICATION_BASIS"),
    ((5, 4), IDS[0], (IDS[2],), "PENDING_IDS"),
    ((5,), IDS[0], (), "NOT_MULTIPLE_IDS"),
    ((5, 4), IDS[2], (), "INVALID_CONFIRMED_PRIMARY"),
])
def test_review_rows_keep_warnings_and_never_enter_submission_text(
        counts, primary, pending, warning):
    item = row(counts, primary=primary, pending=pending)
    view = service.report_view([item])
    assert warning in view["items"][0]["warning_codes"]
    assert view["items"][0]["note"]
    assert view["ready_total"] == 0 and view["needs_review_total"] == 1
    assert view["text"] == service.to_text([item]) == ""
    exported = csv_row(item)
    assert exported["Dòng gửi Scopus (chỉ hồ sơ đủ điều kiện)"] == ""
    assert exported["Ghi chú"] == item.note


def test_confirmed_lower_count_primary_is_preserved_in_every_review_representation():
    item = row(primary=IDS[1])
    view = service.row_view(item)
    assert view["confirmed_primary_scopus_id"] == IDS[1]
    assert view["suggested_primary_scopus_id"] == IDS[0]
    assert view["ids"][0]["scopus_id"] == IDS[1]
    assert item.line.startswith(f"Synthetic Lecturer {item.email} {IDS[1]} (4)")
    assert csv_row(item)["ID chính đã xác nhận"] == IDS[1]
    assert item.chosen_primary_scopus_id == IDS[1]


def test_only_safe_groups_enter_txt_and_json_clipboard_as_name_email_ids():
    safe = row()
    unsafe = row(primary=None)
    view = service.report_view([safe, unsafe])
    expected = f"Synthetic Lecturer {safe.email} {IDS[0]} (5) {IDS[1]} (4)\n"
    assert view["text"] == service.to_text([safe, unsafe]) == expected
    assert view["text_scope"] == "READY_FOR_SCOPUS"
    assert (view["total"], view["ready_total"], view["needs_review_total"]) == (2, 1, 1)
    assert csv_row(safe)["Dòng gửi Scopus (chỉ hồ sơ đủ điều kiện)"] == safe.line


def test_empty_report_and_zero_publications():
    assert service.to_text([]) == ""
    assert service.report_view([])["ready_total"] == 0
    item = row((0, 0), distinct=0)
    assert service.row_view(item)["distinct_publication_count"] == 0


def test_csv_remains_utf8_bom_and_spreadsheet_safe():
    item = row()
    item.full_name = "=SUM(1,2)"
    item.email = "+unsafe@example.invalid"
    assert service.to_csv([item]).startswith(b"\xef\xbb\xbf")
    assert csv_row(item)["Họ tên"] == "'=SUM(1,2)"
    assert csv_row(item)["Email"] == "'+unsafe@example.invalid"


def test_internal_clipboard_comments_do_not_become_fake_people_when_pasted_again():
    item = row(primary=IDS[1])
    text = f"# INTERNAL REVIEW\n# {item.note}\n{item.line}\n"
    parsed = service.parse_list(text)
    assert len(parsed) == 1
    assert parsed[0].raw_name == item.full_name
    assert parsed[0].scopus_ids == [IDS[1], IDS[0]]


def test_comparison_clipboard_is_internal_and_keeps_unapproved_claim_context(monkeypatch):
    item = row(primary=IDS[1])
    lecturer = SimpleNamespace(id=item.lecturer_id, full_name=item.full_name,
                               email=item.email, is_active=True)
    db = MagicMock()
    db.scalars.return_value = [lecturer]
    monkeypatch.setattr(service, "_find_lecturer", lambda *args: (lecturer, "email"))
    monkeypatch.setattr(service, "_approved_ids", lambda *args: IDS[:2])
    monkeypatch.setattr(service, "build_merge_list", lambda *args: [item])
    monkeypatch.setattr(service, "_id_statuses", lambda *args: {
        sid: service.IdStatus(sid, True, None, 5) for sid in IDS})
    result = service.compare_list(db, f"Synthetic Lecturer\t{item.email}\t{IDS[0]} {IDS[2]}")
    assert result["text_scope"] == "INTERNAL_REVIEW"
    assert result["text"].startswith("# DANH SÁCH RÀ SOÁT NỘI BỘ")
    assert "KHÔNG DÙNG GỬI SCOPUS" in result["text"]
    assert "Có ID nguồn chưa được duyệt" in result["text"]
    assert item.note in result["text"]
    assert result["people"][0]["unlinked_ids"][0]["scopus_id"] == IDS[2]
    assert result["people"][0]["merge_report"]["confirmed_primary_scopus_id"] == IDS[1]
    db.add.assert_not_called()
    db.commit.assert_not_called()


@pytest.mark.parametrize("format", ["json", "csv", "txt"])
def test_endpoint_uses_shared_report_and_audits_the_actual_export_count(monkeypatch, format):
    from app.api.v1.endpoints.lecturers import scopus_merge_list

    safe, unsafe = row(), row(primary=IDS[1])
    monkeypatch.setattr(service, "build_merge_list", lambda db: [safe, unsafe])
    db = MagicMock()
    admin = SimpleNamespace(id=uuid.UUID(int=42))
    result = scopus_merge_list(admin, db, format=format)
    if format == "json":
        assert result == service.report_view([safe, unsafe])
        db.add.assert_not_called()
        db.commit.assert_not_called()
        return
    event = db.add.call_args.args[0]
    assert event.event_metadata["record_count"] == (1 if format == "txt" else 2)
    assert event.event_metadata["scope"] == (
        "READY_FOR_SCOPUS" if format == "txt" else "INTERNAL_REVIEW")
    assert event.event_metadata["report_record_count"] == 2
    db.commit.assert_called_once()
    if format == "txt":
        assert result.body.decode("utf-8") == service.to_text([safe, unsafe])
        assert "de_nghi_gop_scopus_id" in result.headers["content-disposition"]
    else:
        assert result.body == service.to_csv([safe, unsafe])
        assert "ra_soat_gop_scopus_id" in result.headers["content-disposition"]


def test_zero_paper_id_is_a_note_not_a_blocker_once_primary_is_confirmed():
    item = row((5, 0), primary=IDS[0])
    assert "ZERO_PUBLICATION_COUNT" in item.warning_codes  # still shown to the reviewer
    assert item.ready_for_scopus
    assert item.line in service.to_text([item]) and f"{IDS[1]} (0)" in item.line
    assert not row((0, 0), primary=IDS[0]).ready_for_scopus  # no paper at all still blocks
