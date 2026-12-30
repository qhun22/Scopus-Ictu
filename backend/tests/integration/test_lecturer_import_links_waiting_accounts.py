"""D-01: a LECTURER account created before its profile is linked by the lecturer import."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

from app.core.security import password_hasher
from app.models.governance import User
from app.models.master_lecturer import Lecturer
from app.services.lecturer_dataset.importer import LecturerImportService
from tests.fixtures.scopus_incremental import lecturer_bytes
from tests.integration.test_scopus_incremental_pipeline import pipeline as pipeline


def _account(db, email: str, role: str = "LECTURER") -> User:
    now = datetime.now(UTC)
    user = User(
        id=uuid.uuid4(),
        email=email,
        password_hash=password_hasher.hash("SyntheticPassword123!"),
        display_name="Synthetic account",
        role=role,
        lecturer_id=None,
        is_active=True,
        version=1,
        auth_version=1,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    db.commit()
    return user


def test_waiting_lecturer_account_is_linked_by_exact_email_only(pipeline):
    db = pipeline.db
    waiting = _account(db, "L1@example.invalid")  # case differs from the dataset
    stranger = _account(db, "nobody@example.invalid")
    reviewer = _account(db, "l2@example.invalid", role="REVIEWER")

    LecturerImportService().import_dataset(
        db, filename="lecturers.json", content=lecturer_bytes(), actor=pipeline.admin
    )

    db.refresh(waiting)
    db.refresh(stranger)
    db.refresh(reviewer)
    lecturer = db.query(Lecturer).filter(Lecturer.email == "l1@example.invalid").one()
    assert waiting.lecturer_id == lecturer.id
    assert stranger.lecturer_id is None
    assert reviewer.lecturer_id is None  # staff accounts are never turned into lecturer links


def test_profile_already_held_by_another_account_is_not_relinked(pipeline):
    db = pipeline.db
    LecturerImportService().import_dataset(
        db, filename="lecturers.json", content=lecturer_bytes(), actor=pipeline.admin
    )
    lecturer = db.query(Lecturer).filter(Lecturer.email == "l1@example.invalid").one()
    holder = _account(db, "holder@example.invalid")
    holder.lecturer_id = lecturer.id
    db.commit()
    late = _account(db, "l1@example.invalid".upper())

    LecturerImportService().import_dataset(
        db, filename="lecturers-again.json", content=lecturer_bytes(), actor=pipeline.admin
    )

    db.refresh(late)
    db.refresh(holder)
    assert late.lecturer_id is None
    assert holder.lecturer_id == lecturer.id
