"""Synthetic incremental snapshots. No real ICTU data or external DOI requests."""

import csv
import io
import json

IDS = ["99999020101", "99999020102", "99999020103", "99999020201", "99999020301", "99999020401"]
NAMES = [
    "Nguyễn Mô Phỏng An",
    "Nguyễn Mô Phỏng An",
    "Nguyễn Mô Phỏng An",
    "Trần Giả Lập Bình",
    "Chi Mô Phỏng Lê",
    "Dũng Giả Lập Vũ",
]
LECTURERS = [
    "Nguyễn Mô Phỏng An",
    "Trần Giả Lập Bình",
    "Trần Giả Lập Bình",
    "Lê Mô Phỏng Chi",
    "Vũ Giả Lập Dũng",
]
HEADERS = [
    "EID",
    "DOI",
    "Title",
    "Source title",
    "Year",
    "Cited by",
    "Document Type",
    "Publication Stage",
    "Open Access",
    "Authors",
    "Author full names",
    "Author(s) ID",
    "Affiliations",
    "Authors with affiliations",
]
ICTU = "Thai Nguyen University of Information and Communication Technology"


def lecturer_bytes() -> bytes:
    rows = [
        {
            "full_name": name,
            "institutional_email": f"l{index}@example.invalid",
            "academic_degree": None,
            "faculty": "Synthetic Faculty",
            "department": f"Synthetic Department {index}",
            "is_active": True,
            "staff_code": f"SYN-L{index}",
            "source_id": f"synthetic-{index}",
            "provenance": {
                "source_name": "Synthetic directory",
                "source_system": "synthetic_incremental",
                "source_urls": [f"https://lecturers.example.invalid/incremental/l{index}"],
                "source_record_id": f"synthetic-{index}",
                "retrieved_at": "2026-12-01T00:00:00Z",
            },
            "known_publications": [],
        }
        for index, name in enumerate(LECTURERS, 1)
    ]
    return json.dumps(
        {
            "dataset": {
                "name": "Synthetic incremental directory",
                "schema_version": "1.0",
                "institution": "Synthetic ICTU fixture",
                "source": "Synthetic",
                "source_system": "synthetic_incremental",
                "source_url": "https://lecturers.example.invalid/incremental",
                "generated_at": "2026-12-01T00:00:00Z",
                "parser_version": "synthetic/1",
                "record_count": len(rows),
            },
            "lecturers": rows,
        },
        ensure_ascii=False,
    ).encode()


def paper(index: int, author_indices: list[int] | None = None) -> dict[str, str]:
    if author_indices is None:
        author_ids, names = [str(99880000000 + index)], [f"Synthetic Auxiliary Author {index}"]
    else:
        author_ids, names = [IDS[i] for i in author_indices], [NAMES[i] for i in author_indices]
    return {
        "EID": f"2-s2.0-{99999020000 + index}",
        "DOI": f"10.99999/g02a-p{index:02}",
        "Title": f"Synthetic Gate02 P{index:02}",
        "Source title": "Synthetic Journal",
        "Year": "2025",
        "Cited by": "1",
        "Document Type": "Article",
        "Publication Stage": "Final",
        "Open Access": "",
        "Authors": "; ".join(names),
        "Author full names": "; ".join(
            f"{n} ({sid})" for n, sid in zip(names, author_ids, strict=True)
        ),
        "Author(s) ID": "; ".join(author_ids),
        "Affiliations": "",
        "Authors with affiliations": "",
    }


def snapshots(scale: bool = False) -> tuple[list[dict], list[dict], dict]:
    v1 = [
        paper(1, [0]),
        paper(2, [0]),
        paper(3, [0, 1]),
        paper(4, [3]),
        paper(5, [4]),
        paper(6, [5]),
    ]
    v2 = [dict(row) for row in v1 if not row["EID"].endswith("004")]
    v2[0]["DOI"] = " HTTPS://DOI.ORG/10.99999/G02A-P01 "
    v2[1].update({"Title": "Synthetic Gate02 P02 revised", "Cited by": "9"})
    v2 += [paper(7, [1]), paper(8, [1]), paper(9, [1]), paper(10, [2]), dict(v2[0])]
    expected = {
        "v1_raw": 6,
        "v2_raw": 10,
        "v1_canonical": 6,
        "v2_canonical": 10,
        "v2_new": 4,
        "v2_existing": 5,
        "v2_metadata_changed": 1,
        "v2_intra_duplicate": 1,
        "v2_failed": 0,
        "v2_valid": 10,
        "v2_invalid": 0,
        "provenance_total": 16,
        "v1_authors": 5,
        "v2_authors": 6,
        "new_authors": 1,
        "v1_associations": 7,
        "v2_associations": 11,
        "omitted_canonical_retained": 1,
        "v1_candidates": 5,
        "v2_candidates": 6,
        "v1_affiliation_resolutions": 14,
        "v2_affiliation_resolutions": 22,
        "v1_affiliation_entries": 7,
        "v2_affiliation_entries": 11,
    }
    if scale:
        # 654 old fillers; omit 10 of them in V2, revise 40, add 246 truly new ones.
        v1 += [paper(i) for i in range(11, 665)]
        fillers = [paper(i) for i in range(11, 655)]
        for row in fillers[:40]:
            row["Title"] += " revised"
        v2 += fillers + [paper(i) for i in range(665, 911)]
        expected.update(
            {
                "v1_raw": 660,
                "v2_raw": 900,
                "v1_canonical": 660,
                "v2_canonical": 910,
                "v2_new": 250,
                "v2_existing": 609,
                "v2_metadata_changed": 41,
                "v2_valid": 900,
                "provenance_total": 1560,
                "v1_authors": 659,
                "v2_authors": 906,
                "new_authors": 247,
                "v1_associations": 661,
                "v2_associations": 911,
                "omitted_canonical_retained": 11,
                "v1_affiliation_resolutions": 1322,
                "v2_affiliation_resolutions": 1822,
                "v1_affiliation_entries": 661,
                "v2_affiliation_entries": 911,
            }
        )
    return v1, v2, expected


def csv_bytes(rows: list[dict], *, bom: bool = False) -> bytes:
    stream = io.StringIO()
    writer = csv.DictWriter(stream, fieldnames=HEADERS, lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return (("\ufeff" if bom else "") + stream.getvalue()).encode()


def offline_bundle(directory, rows):
    directory.mkdir(parents=True, exist_ok=True)
    works = {}
    for row in rows:
        doi = row["DOI"].strip().lower().removeprefix("https://doi.org/")
        names = row["Authors"].split(";")
        affiliation = "Synthetic Outside University" if row["EID"].endswith("006") else ICTU
        works[doi] = {
            "source": "crossref",
            "query_doi": doi,
            "retrieved_at": "2026-12-01T00:00:00Z",
            "http": 200,
            "work": {
                "DOI": doi,
                "author": [
                    {"given": name.strip(), "family": "", "affiliation": [{"name": affiliation}]}
                    for name in names
                ],
            },
        }
    (directory / "crossref_works.jsonl").write_text(
        "\n".join(json.dumps(w, ensure_ascii=False) for w in works.values()) + "\n",
        encoding="utf-8",
    )
    (directory / "openalex_works.jsonl").write_text("", encoding="utf-8")
    (directory / "orcid_external_ids.json").write_text("{}", encoding="utf-8")
    return directory
