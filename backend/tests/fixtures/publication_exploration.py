"""Synthetic exploration catalogue, reusable by PostgreSQL and browser checks."""

import uuid
from datetime import UTC, datetime, timedelta

from app.models.candidate import LecturerScopusCandidate
from app.models.identity import LecturerScopusIdentity
from app.models.master_lecturer import Lecturer
from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport


def seed_exploration(db):
    now = datetime.now(UTC)
    authors = [
        ScopusAuthor(id=uuid.uuid4(), scopus_id=str(91001 + i), preferred_name=name)
        for i, name in enumerate(["Canonical A", "Canonical B", "Canonical C", "Pending D"])
    ]
    lecturer = Lecturer(
        id=uuid.uuid4(),
        full_name="Giảng viên Minh họa",
        full_name_normalized="giang vien minh hoa",
        email="exploration@example.invalid",
        staff_code="SYNTH-EXP",
        is_active=True,
    )
    db.add_all([*authors, lecturer])
    db.flush()
    identities = [
        LecturerScopusIdentity(
            id=uuid.uuid4(),
            lecturer_id=lecturer.id,
            scopus_author_id=a.id,
            status="APPROVED" if i < 2 else "CANDIDATE",
        )
        for i, a in enumerate(authors[:3])
    ]
    db.add_all(identities)
    db.add(
        LecturerScopusCandidate(
            lecturer_id=lecturer.id, scopus_author_id=authors[3].id, status="PENDING"
        )
    )
    publications = []
    for i, (dtype, source, slots) in enumerate(
        [
            ("Article", "Synthetic Journal", [0, 1, 2]),
            ("Conference Paper", "Synthetic Proceedings", [0]),
            ("Review", "Synthetic Journal", [2, 0, 3]),
            ("Book", "Synthetic Book", [2, 3, 0]),
            ("Book Chapter", "Synthetic Book", [3, 2]),
            ("Article", "Unknown Source", [2]),
            (None, None, []),
        ]
    ):
        pub = Publication(
            id=uuid.uuid4(),
            eid=f"2-s2.0-99000000{i}",
            title=f"Synthetic {i}: Tiếng Việt & {{braces}} 50% #_ \\ test",
            title_normalized=f"synthetic {i}",
            year=2026 if i < 4 else 2025,
            source_title=source,
            document_type=dtype,
            doi="https://doi.org/10.1000/EXPLORATION" if i == 0 else None,
            volume="4" if i == 0 else None,
            issue="2" if i == 0 else None,
            page_start="10" if i == 0 else None,
            page_end="20" if i == 0 else None,
        )
        db.add(pub)
        db.flush()
        for order, author_index in enumerate(slots, 1):
            db.add(
                PublicationAuthor(
                    publication_id=pub.id,
                    scopus_author_id=authors[author_index].id,
                    author_order=order,
                )
            )
        publications.append(pub)
        if i != 6:
            payload = {
                "EID": pub.eid,
                "Title": pub.title,
                "Source title": source,
                "Source Type": "Journal"
                if i in {0, 2}
                else "Conference Proceeding"
                if i == 1
                else "Book",
                "Author(s) ID": "; ".join(authors[a].scopus_id for a in slots),
                "Authors": "; ".join(
                    ["Nguyễn, Văn A", "Research & Development Group", "Lê, Thị C"][n % 3]
                    for n in range(len(slots))
                ),
                "Author Keywords": "Đối sánh; entity resolution; ĐỐI SÁNH; data, science; 100%_safe"
                if i == 0
                else "",
                "Index Keywords": "Index only; Scopus" if i == 0 else "",
                "Abstract": "Tóm tắt tiếng Việt. Synthetic abstract <script>not executable</script>"
                if i == 0
                else "",
                "private_email": "not-public@example.invalid",
            }
            if i == 5:
                payload.pop("Authors")  # incomplete source, cannot assert single/last
                payload.pop("Source Type")
            add_source(db, pub, payload, i, now + timedelta(seconds=i))
            if i == 0:
                add_source(
                    db,
                    pub,
                    {
                        **payload,
                        "Author Keywords": "New version term",
                        "Abstract": "Changed abstract",
                    },
                    20,
                    now + timedelta(seconds=20),
                )
    db.flush()
    return {
        "publications": publications,
        "authors": authors,
        "lecturer": lecturer,
        "identities": identities,
    }


def add_source(db, pub, payload, number, when):
    batch = ScopusImport(
        id=uuid.uuid4(),
        file_name=f"synthetic-source-{number}.csv",
        file_sha256=f"{number + 1:064x}",
        status="APPLIED",
        created_at=when,
    )
    db.add(batch)
    db.flush()
    raw = RawScopusRecord(
        id=uuid.uuid4(),
        import_id=batch.id,
        row_number=1,
        row_hash=f"{number + 100:064x}",
        eid_raw=pub.eid,
        raw_payload=payload,
        validation_status="VALID",
    )
    db.add(raw)
    db.flush()
    db.add(PublicationRawSource(publication_id=pub.id, raw_record_id=raw.id))
    db.flush()
    return raw
