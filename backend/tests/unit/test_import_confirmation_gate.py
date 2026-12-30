"""D-02: normalization must refuse a STAGED import that was never confirmed (FR-04)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from app.core.exceptions import APIError
from app.services.scopus_import_service import (
    is_import_confirmed,
    require_confirmed_for_normalization,
)


def _item(status="STAGED", confirmed_at=None, summary=None):
    return SimpleNamespace(status=status, confirmed_at=confirmed_at, normalization_summary=summary)


def _db_returning(item):
    db = MagicMock()
    db.query.return_value.filter.return_value.first.return_value = item
    return db


@pytest.mark.parametrize(
    ("item", "expected"),
    [
        (_item(), False),
        (_item(confirmed_at=datetime.now(UTC)), True),
        (_item(summary={"status": "COMPLETED"}), True),  # normalized before the column existed
        (_item(status="APPLIED"), True),
    ],
)
def test_is_import_confirmed(item, expected) -> None:
    assert is_import_confirmed(item) is expected


def test_unconfirmed_staged_import_is_refused_with_409() -> None:
    with pytest.raises(APIError) as exc:
        require_confirmed_for_normalization(_db_returning(_item()), uuid.uuid4())
    assert exc.value.status_code == 409
    assert exc.value.code == "IMPORT_NOT_CONFIRMED"


def test_confirmed_import_passes_the_gate() -> None:
    item = _item(confirmed_at=datetime.now(UTC))
    require_confirmed_for_normalization(_db_returning(item), uuid.uuid4())


def test_missing_import_is_404() -> None:
    with pytest.raises(APIError) as exc:
        require_confirmed_for_normalization(_db_returning(None), uuid.uuid4())
    assert exc.value.status_code == 404


def test_non_completed_import_is_left_to_the_existing_eligibility_check() -> None:
    # A still-parsing import is not "unconfirmed"; normalize_existing_import answers with
    # IMPORT_NOT_ELIGIBLE_FOR_NORMALIZATION as before.
    require_confirmed_for_normalization(_db_returning(_item(status="PARSING")), uuid.uuid4())
