"""Reason quality check used by the homonym guard (no database)."""

import pytest

from app.services.review_reason_quality import assess_reason


@pytest.mark.parametrize(("reason", "problem"), [
    ("", "EMPTY"),
    ("ok", "PLACEHOLDER"),
    ("Đồng ý", "PLACEHOLDER"),
    ("đã đối chiếu, chính xác", "PLACEHOLDER"),
    ("Trùng tên, cùng ICTU", "NAME_OR_UNIT_ONLY"),
    ("asdf qwer zxcv tyu", "GIBBERISH"),
    ("bla bla bla bla", "REPETITIVE"),
    ("ok https://example.invalid/x", "TOO_SHORT"),
])
def test_formal_or_empty_reasons_are_refused(reason, problem):
    assert problem in assess_reason(reason)


@pytest.mark.parametrize("reason", [
    "Đã đối chiếu với danh sách tại https://example.invalid/ds-tac-gia",
    "Hồ sơ Scopus ghi ORCID 0000-0002-1825-0097 của giảng viên",
    "Bài 10.9999/abc.123 có email giảng viên trong địa chỉ liên hệ",
    "Giảng viên trả lời email ngày 03/12/2026 xác nhận hồ sơ Scopus này",
])
def test_reasons_citing_a_source_are_not_mistaken_for_gibberish(reason):
    assert assess_reason(reason) == ()


def test_the_matched_name_is_not_counted_as_content():
    assert "NAME_OR_UNIT_ONLY" in assess_reason(
        "Nguyen Van An ICTU", ignore_names=("Nguyễn Văn An",))
