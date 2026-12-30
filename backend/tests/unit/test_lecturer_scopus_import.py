"""JSON import references and review plans, using only synthetic in-memory SQLite."""

import copy
import json
from unittest import TestCase
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.governance import User
from app.models.identity import LecturerScopusIdentity
from app.models.lecturer_primary_scopus import LecturerPrimaryScopusEvent
from app.models.master_lecturer import Lecturer, LecturerSourceSnapshot
from app.models.publication import ScopusAuthor
from app.services.lecturer_dataset.importer import LecturerImportService, LecturerPreviewService
from app.services.lecturer_dataset.parser import DatasetValidationError, parse_and_validate
from app.services.lecturer_dataset.scopus_references import pending_scopus_imports
from tests.source_staging_fixtures import make_sqlite_engine


def dataset():
    url = "https://repository.example.invalid/giang-vien/synthetic/"
    return {
        "dataset": {"schema_version": "1.1", "record_count": 1, "name": "Synthetic"},
        "lecturers": [{
            "source_id": url, "profile_url": url, "full_name": "Synthetic Lecturer",
            "institutional_email": "lecturer@example.invalid", "academic_degree": "TS",
            "is_active": True, "scopus_ids": ["57000000001", "57000000002"],
            "primary_scopus_id": "57000000002",
            "provenance": {"source_system": "ictu_dspace_archive", "source_urls": [url]},
        }],
    }


class LecturerScopusImportTests(TestCase):
    def setUp(self):
        self.engine = make_sqlite_engine()
        self.db = Session(self.engine)
        self.addCleanup(self.engine.dispose)
        self.addCleanup(self.db.close)
        self.actor = User(
            id=uuid4(), email="admin@example.invalid", password_hash="synthetic",
            display_name="Synthetic Admin", role="ADMIN", is_active=True,
        )
        self.db.add(self.actor)
        self.db.commit()

    def preview(self, payload):
        return LecturerPreviewService().preview(
            self.db, filename="synthetic.json", content=json.dumps(payload).encode(),
        )

    def import_dataset(self, payload):
        return LecturerImportService().import_dataset(
            self.db, filename="synthetic.json", content=json.dumps(payload).encode(),
            actor=self.actor,
        )

    def assert_no_identity_approval(self):
        for model in (LecturerScopusIdentity, LecturerPrimaryScopusEvent):
            self.assertEqual(self.db.scalar(select(func.count()).select_from(model)), 0)

    def test_parser_preserves_ids_as_strings_and_primary(self):
        payload = dataset()
        payload["lecturers"][0]["scopus_ids"][0] = " 57000000001 "
        result = parse_and_validate(json.dumps(payload).encode())["lecturers"][0]
        self.assertEqual(result["scopus_ids"], ["57000000001", "57000000002"])
        self.assertEqual(result["primary_scopus_id"], "57000000002")

    def test_invalid_ids_are_rejected_instead_of_silently_dropped(self):
        bad_values = [None, "57000000001", [57000000001], ["abc"], [""]]
        for ids in bad_values:
            with self.subTest(ids=ids):
                payload = dataset()
                payload["lecturers"][0]["scopus_ids"] = ids
                with self.assertRaises(DatasetValidationError):
                    parse_and_validate(json.dumps(payload).encode())

    def test_duplicate_ids_and_unlisted_primary_are_rejected(self):
        for overrides in [
            {"scopus_ids": ["57000000001", "57000000001"]},
            {"primary_scopus_id": "57000000003"},
            {"primary_scopus_id": 57000000002},
        ]:
            with self.subTest(overrides=overrides):
                payload = dataset()
                payload["lecturers"][0].update(overrides)
                with self.assertRaises(DatasetValidationError):
                    parse_and_validate(json.dumps(payload).encode())

    def test_preview_lists_every_pair_without_creating_any_records(self):
        result = self.preview(dataset())
        self.assertEqual(result.create, 1)
        self.assertEqual(len(result.scopus_review_items), 1)
        item = result.scopus_review_items[0]
        self.assertIsNone(item["lecturer_id"])
        self.assertEqual(item["scopus_ids"], ["57000000001", "57000000002"])
        self.assertEqual(item["primary_scopus_id"], "57000000002")
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Lecturer)), 0)
        self.assertEqual(
            self.db.scalar(select(func.count()).select_from(LecturerSourceSnapshot)), 0,
        )
        self.assert_no_identity_approval()

    def test_import_keeps_references_and_resolves_real_uuid_for_explicit_review(self):
        result = self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        snapshot = self.db.scalar(select(LecturerSourceSnapshot))
        self.assertEqual(UUID(result.scopus_review_items[0]["lecturer_id"]), lecturer.id)
        self.assertEqual(snapshot.raw_payload["scopus_ids"], ["57000000001", "57000000002"])
        self.assertEqual(snapshot.raw_payload["primary_scopus_id"], "57000000002")
        self.assert_no_identity_approval()

    def test_reimport_plan_uses_existing_lecturer_not_a_new_uuid(self):
        first = self.import_dataset(dataset())
        second = self.import_dataset(copy.deepcopy(dataset()))
        self.assertEqual(first.scopus_review_items, second.scopus_review_items)
        self.assertEqual(second.created, 0)
        self.assertEqual(self.db.scalar(select(func.count()).select_from(Lecturer)), 1)
        self.assert_no_identity_approval()

    def test_legacy_json_without_scopus_fields_still_imports(self):
        payload = dataset()
        del payload["lecturers"][0]["scopus_ids"]
        del payload["lecturers"][0]["primary_scopus_id"]
        self.assertEqual(self.preview(payload).scopus_review_items, [])
        self.assertEqual(self.import_dataset(payload).scopus_review_items, [])
        self.assert_no_identity_approval()

    def test_retained_ids_are_available_after_import_without_reupload(self):
        result = self.import_dataset(dataset())
        items = pending_scopus_imports(self.db)
        self.assertEqual(items, result.scopus_review_items)
        lid = UUID(items[0]["lecturer_id"])
        self.assertEqual(pending_scopus_imports(self.db, lid), items)
        self.assertEqual(pending_scopus_imports(self.db, uuid4()), [])
        self.assert_no_identity_approval()

    def test_latest_empty_reference_list_does_not_revive_an_older_import(self):
        self.import_dataset(dataset())
        payload = dataset()
        payload["lecturers"][0].update(scopus_ids=[], primary_scopus_id=None)
        self.import_dataset(payload)
        self.assertEqual(pending_scopus_imports(self.db), [])

    def test_reviewed_ids_disappear_from_pending_only_after_primary_is_confirmed(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        primary_identity = None
        for sid in ["57000000001", "57000000002"]:
            author = ScopusAuthor(id=uuid4(), scopus_id=sid, preferred_name=sid)
            identity = LecturerScopusIdentity(
                id=uuid4(), lecturer_id=lecturer.id, scopus_author_id=author.id,
                status="APPROVED",
            )
            self.db.add_all([author, identity])
            primary_identity = identity
        self.db.flush()
        self.assertEqual(len(pending_scopus_imports(self.db)), 1)
        self.db.add(LecturerPrimaryScopusEvent(
            seq=1, lecturer_id=lecturer.id, identity_id=primary_identity.id,
            action="SET", reason="Synthetic reviewer confirmation", acted_by_user_id=self.actor.id,
        ))
        self.db.flush()
        self.assertEqual(pending_scopus_imports(self.db), [])


    def _identity(self, lecturer_id, scopus_id, status):
        author = self.db.scalar(select(ScopusAuthor).where(ScopusAuthor.scopus_id == scopus_id))
        if author is None:
            author = ScopusAuthor(id=uuid4(), scopus_id=scopus_id, preferred_name=scopus_id)
            self.db.add(author)
        self.db.add(LecturerScopusIdentity(
            id=uuid4(), lecturer_id=lecturer_id, scopus_author_id=author.id, status=status,
        ))
        self.db.flush()

    def test_revoked_pair_is_not_proposed_again_from_an_older_file(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        self._identity(lecturer.id, "57000000002", "REVOKED")
        items = pending_scopus_imports(self.db)
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["scopus_ids"], ["57000000001"])
        self.assertIsNone(items[0]["primary_scopus_id"])  # primary pointed at the revoked ID

    def test_all_ids_settled_by_review_removes_the_item(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        self._identity(lecturer.id, "57000000001", "REVOKED")
        self._identity(lecturer.id, "57000000002", "REJECTED")
        self.assertEqual(pending_scopus_imports(self.db), [])

    def test_id_approved_for_another_lecturer_is_dropped(self):
        self.import_dataset(dataset())
        other = Lecturer(id=uuid4(), full_name="Other Lecturer",
                         full_name_normalized="other lecturer", is_active=True)
        self.db.add(other)
        self.db.flush()
        self._identity(other.id, "57000000001", "APPROVED")
        items = pending_scopus_imports(self.db)
        self.assertEqual(items[0]["scopus_ids"], ["57000000002"])
        self.assertEqual(items[0]["primary_scopus_id"], "57000000002")

    def test_inactive_profile_is_not_in_the_notice_but_stays_on_its_own_profile(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        lecturer.is_active = False
        self.db.flush()
        self.assertEqual(pending_scopus_imports(self.db), [])
        own = pending_scopus_imports(self.db, lecturer.id)
        self.assertEqual([i["scopus_ids"] for i in own], [["57000000001", "57000000002"]])
        self.assertEqual(own[0]["primary_scopus_id"], "57000000002")

    def test_inactive_lecturer_ids_are_offered_for_restore_after_import(self):
        # Employment status does not decide who owns a Scopus Author ID.
        payload = dataset()
        payload["lecturers"][0]["is_active"] = False
        preview = self.preview(payload)
        self.assertEqual([i["scopus_ids"] for i in preview.scopus_review_items],
                         [["57000000001", "57000000002"]])
        result = self.import_dataset(payload)
        lecturer = self.db.scalar(select(Lecturer))
        self.assertFalse(lecturer.is_active)
        self.assertEqual(len(result.scopus_review_items), 1)
        item = result.scopus_review_items[0]
        self.assertEqual(UUID(item["lecturer_id"]), lecturer.id)
        self.assertEqual(item["scopus_ids"], ["57000000001", "57000000002"])
        self.assertEqual(item["primary_scopus_id"], "57000000002")
        self.assert_no_identity_approval()  # offering is not approving

    def test_inactive_lecturer_restore_still_respects_reviewer_decisions(self):
        payload = dataset()
        payload["lecturers"][0]["is_active"] = False
        self.import_dataset(payload)
        lecturer = self.db.scalar(select(Lecturer))
        self._identity(lecturer.id, "57000000002", "REVOKED")
        self.db.commit()
        result = self.import_dataset(payload)
        self.assertEqual([i["scopus_ids"] for i in result.scopus_review_items],
                         [["57000000001"]])
        self.assertIsNone(result.scopus_review_items[0]["primary_scopus_id"])

    def test_inactive_namesake_never_takes_an_id_approved_for_the_active_lecturer(self):
        payload = dataset()
        payload["lecturers"][0]["is_active"] = False
        self.import_dataset(payload)
        retired = self.db.scalar(select(Lecturer))
        namesake = Lecturer(id=uuid4(), full_name=retired.full_name,
                            full_name_normalized=retired.full_name_normalized, is_active=True)
        self.db.add(namesake)
        self.db.flush()
        self._identity(namesake.id, "57000000002", "APPROVED")
        self.db.commit()
        result = self.import_dataset(payload)
        self.assertEqual([(UUID(i["lecturer_id"]), i["scopus_ids"])
                          for i in result.scopus_review_items],
                         [(retired.id, ["57000000001"])])
        self.assertIsNone(result.scopus_review_items[0]["primary_scopus_id"])

    def test_preview_counts_follow_reviewer_decisions_for_existing_lecturers(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        self._identity(lecturer.id, "57000000001", "REJECTED")
        self.db.commit()
        preview = self.preview(dataset())
        self.assertEqual([i["scopus_ids"] for i in preview.scopus_review_items],
                         [["57000000002"]])

    def test_import_result_respects_earlier_review_decisions(self):
        self.import_dataset(dataset())
        lecturer = self.db.scalar(select(Lecturer))
        self._identity(lecturer.id, "57000000001", "REVOKED")
        self.db.commit()
        result = self.import_dataset(dataset())
        self.assertEqual([i["scopus_ids"] for i in result.scopus_review_items], [["57000000002"]])


def mixed_dataset():
    """One active lecturer with two IDs and one inactive lecturer with one ID."""
    payload = dataset()
    url = "https://repository.example.invalid/giang-vien/synthetic-inactive/"
    payload["lecturers"].append({
        "source_id": url, "profile_url": url, "full_name": "Synthetic Inactive Lecturer",
        "institutional_email": "inactive@example.invalid", "academic_degree": "TS",
        "is_active": False, "scopus_ids": ["57000000003"], "primary_scopus_id": "57000000003",
        "provenance": {"source_system": "ictu_dspace_archive", "source_urls": [url]},
    })
    payload["dataset"]["record_count"] = 2
    return payload


class ScopusRestoreScopeTests(TestCase):
    """Before and after import the screen counts active and inactive lecturers apart."""

    setUp = LecturerScopusImportTests.setUp
    preview = LecturerScopusImportTests.preview
    import_dataset = LecturerScopusImportTests.import_dataset
    assert_no_identity_approval = LecturerScopusImportTests.assert_no_identity_approval
    _identity = LecturerScopusImportTests._identity

    def _by_name(self, items):
        return {i["full_name"]: (i["scopus_ids"], i["is_active"]) for i in items}

    def _inactive(self):
        return self.db.scalar(select(Lecturer).where(Lecturer.is_active.is_(False)))

    def test_preview_and_import_items_carry_each_lecturers_status(self):
        expected = {"Synthetic Lecturer": (["57000000001", "57000000002"], True),
                    "Synthetic Inactive Lecturer": (["57000000003"], False)}
        self.assertEqual(self._by_name(self.preview(mixed_dataset()).scopus_review_items), expected)
        self.assertEqual(self._by_name(self.import_dataset(mixed_dataset()).scopus_review_items),
                         expected)
        self.assert_no_identity_approval()

    def test_bulk_notice_keeps_active_only_unless_inactive_is_asked_for(self):
        self.import_dataset(mixed_dataset())
        self.assertEqual(self._by_name(pending_scopus_imports(self.db)),
                         {"Synthetic Lecturer": (["57000000001", "57000000002"], True)})
        self.assertEqual(self._by_name(pending_scopus_imports(self.db, include_inactive=True)), {
            "Synthetic Lecturer": (["57000000001", "57000000002"], True),
            "Synthetic Inactive Lecturer": (["57000000003"], False),
        })

    def test_inactive_profile_offers_its_own_ids(self):
        self.import_dataset(mixed_dataset())
        own = pending_scopus_imports(self.db, self._inactive().id)
        self.assertEqual(self._by_name(own),
                         {"Synthetic Inactive Lecturer": (["57000000003"], False)})
        self.assertEqual(own[0]["primary_scopus_id"], "57000000003")

    def test_inactive_profile_drops_rejected_revoked_and_foreign_ids(self):
        payload = mixed_dataset()
        payload["lecturers"][1]["scopus_ids"] = ["57000000003", "57000000004", "57000000005",
                                                 "57000000006"]
        self.import_dataset(payload)
        inactive = self._inactive()
        active = self.db.scalar(select(Lecturer).where(Lecturer.is_active.is_(True)))
        self._identity(inactive.id, "57000000004", "REJECTED")
        self._identity(inactive.id, "57000000005", "REVOKED")
        self._identity(active.id, "57000000006", "APPROVED")
        for items in (pending_scopus_imports(self.db, inactive.id),
                      [i for i in pending_scopus_imports(self.db, include_inactive=True)
                       if i["lecturer_id"] == str(inactive.id)]):
            self.assertEqual(self._by_name(items),
                             {"Synthetic Inactive Lecturer": (["57000000003"], False)})

    def test_inactive_profile_is_done_once_its_ids_are_approved(self):
        self.import_dataset(mixed_dataset())
        inactive = self._inactive()
        self._identity(inactive.id, "57000000003", "APPROVED")
        identity = self.db.scalar(select(LecturerScopusIdentity).where(
            LecturerScopusIdentity.lecturer_id == inactive.id))
        self.db.add(LecturerPrimaryScopusEvent(
            seq=1, lecturer_id=inactive.id, identity_id=identity.id, action="SET",
            reason="Synthetic reviewer confirmation", acted_by_user_id=self.actor.id,
        ))
        self.db.flush()
        self.assertEqual(pending_scopus_imports(self.db, inactive.id), [])
        self.assertEqual(self._by_name(pending_scopus_imports(self.db, include_inactive=True)),
                         {"Synthetic Lecturer": (["57000000001", "57000000002"], True)})
