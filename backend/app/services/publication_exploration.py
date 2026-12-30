"""Read-only source supplements, conservative author positions and BibTeX.

No canonical updates: raw metadata is a source statement, never a reviewed value.
The public supplement is an allowlist, not access to arbitrary raw cells.
"""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import Counter, defaultdict
from types import SimpleNamespace

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models.publication import (
    Publication,
    PublicationAuthor,
    PublicationRawSource,
    ScopusAuthor,
)
from app.models.scopus_raw import RawScopusRecord, ScopusImport

POSITION_KEYS = (
    "SINGLE_AUTHOR",
    "FIRST_AUTHOR",
    "MIDDLE_AUTHOR",
    "LAST_AUTHOR",
    "AMBIGUOUS",
    "UNKNOWN",
)
CATEGORY_KEYS = (
    "JOURNAL_ARTICLE",
    "CONFERENCE_PAPER",
    "REVIEW",
    "BOOK",
    "BOOK_CHAPTER",
    "ARTICLE_UNSPECIFIED",
    "OTHER_UNKNOWN",
)


def cell(value: object) -> str | None:
    if not isinstance(value, str):
        return None
    value = unicodedata.normalize("NFC", value).strip()
    return (
        value
        if value and value.casefold() not in {"[no abstract available]", "n/a", "null"}
        else None
    )


def keywords(value: object) -> list[str]:
    """Scopus separates terms by semicolons; commas can belong to a term."""
    result, seen = [], set()
    for part in re.split(r"[;\r\n]+", cell(value) or ""):
        term = " ".join(part.split())
        if term and term.casefold() not in seen:
            seen.add(term.casefold())
            result.append(term)
    return result


def load_sources(db: Session, publication_ids: list) -> dict:
    result = defaultdict(list)
    if not publication_ids:
        return result
    # Column projection only (P0 OOM 08/12/2026): selecting whole ScopusImport entities
    # made the driver fetch and parse scopus_imports.normalization_summary (hundreds of KB
    # of JSON) once per raw row, i.e. gigabytes for the statistics over all publications.
    rows = db.execute(
        select(
            PublicationRawSource.publication_id,
            RawScopusRecord.raw_payload,
            RawScopusRecord.row_number,
            ScopusImport.file_name,
            ScopusImport.file_sha256,
            ScopusImport.created_at,
        )
        .join(RawScopusRecord, RawScopusRecord.id == PublicationRawSource.raw_record_id)
        .join(ScopusImport, ScopusImport.id == RawScopusRecord.import_id)
        .where(PublicationRawSource.publication_id.in_(publication_ids))
        .order_by(
            ScopusImport.created_at, ScopusImport.id, RawScopusRecord.row_number, RawScopusRecord.id
        )
    ).all()
    for pid, payload, row_number, file_name, file_sha256, imported_at in rows:
        result[pid].append(
            (
                payload,
                {
                    "file_name": file_name,
                    "file_sha256": file_sha256,
                    "row_number": row_number,
                    "imported_at": imported_at,
                },
            )
        )
    return result


def supplement(sources: list) -> dict:
    variants = []
    for number, (payload, provenance) in enumerate(sources, 1):
        variants.append(
            {
                "source_version": number,
                "author_keywords": keywords(payload.get("Author Keywords")),
                "index_keywords": keywords(payload.get("Index Keywords")),
                "abstract": cell(payload.get("Abstract")),
                "provenance": provenance,
            }
        )
    fingerprints = {
        (tuple(v["author_keywords"]), tuple(v["index_keywords"]), v["abstract"]) for v in variants
    }
    return {
        "policy": "SOURCE_VERSIONS_NOT_VERIFIED",
        "has_differences": len(fingerprints) > 1,
        "versions": variants,
    }


def _parts(value: object) -> list[str]:
    text = (cell(value) or "").strip("; \t\r\n")
    parts = [part.strip() for part in text.split(";")]
    # An empty interior slot cannot establish a complete ordered author list.
    return parts if parts and all(parts) else []


def complete_author_list(authors: list, sources: list) -> bool:
    """Require every linked source to agree with the complete ordered canonical list.

    Alignment uses Scopus IDs and a nonempty name at every slot. Missing source,
    gaps, et al., shortened lists or later author-list drift fail closed.
    """
    if not authors or not sources:
        return False
    if [a.author_order for a in authors] != list(range(1, len(authors) + 1)):
        return False
    ids = [a.scopus_id for a in authors]
    for payload, _ in sources:
        names = _parts(payload.get("Authors"))
        if _parts(payload.get("Author(s) ID")) != ids or len(names) != len(ids):
            return False
        if any(re.search(r"\bet\s+al\b|…|\.\.\.", name, re.I) for name in names):
            return False
    return True


def author_position(orders: list[int], authors: list, complete: bool) -> str:
    orders = sorted(set(orders))
    if len(orders) > 1:
        return "AMBIGUOUS"
    if not orders or not authors or orders[0] not in {a.author_order for a in authors}:
        return "UNKNOWN"
    if complete and len(authors) == 1:
        return "SINGLE_AUTHOR"
    if orders[0] == 1:
        return "FIRST_AUTHOR"
    if not complete:
        return "UNKNOWN"
    return "LAST_AUTHOR" if orders[0] == len(authors) else "MIDDLE_AUTHOR"


def source_type(publication: Publication, sources: list) -> str | None:
    """Only consistent source-type statements whose source title matches canonical."""
    types = set()
    for payload, _ in sources:
        value = cell(payload.get("Source Type")) or cell(payload.get("Source type"))
        if value:
            if cell(payload.get("Source title")) != cell(publication.source_title):
                return None
            types.add(value.casefold())
    return next(iter(types)) if len(types) == 1 else None


def publication_category(publication: Publication, sources: list) -> str:
    dtype = (cell(publication.document_type) or "").casefold()
    if dtype == "article":
        return (
            "JOURNAL_ARTICLE"
            if source_type(publication, sources) == "journal"
            else "ARTICLE_UNSPECIFIED"
        )
    return {
        "conference paper": "CONFERENCE_PAPER",
        "review": "REVIEW",
        "book": "BOOK",
        "book chapter": "BOOK_CHAPTER",
    }.get(dtype, "OTHER_UNKNOWN")


def load_authors(db: Session, publication_ids: list) -> dict:
    result = defaultdict(list)
    if publication_ids:
        for pid, order, sid, name in db.execute(
            select(
                PublicationAuthor.publication_id,
                PublicationAuthor.author_order,
                ScopusAuthor.scopus_id,
                ScopusAuthor.preferred_name,
            )
            .join(ScopusAuthor, ScopusAuthor.id == PublicationAuthor.scopus_author_id)
            .where(PublicationAuthor.publication_id.in_(publication_ids))
            .order_by(PublicationAuthor.publication_id, PublicationAuthor.author_order)
        ):
            result[pid].append(
                SimpleNamespace(author_order=order, scopus_id=sid, preferred_name=name)
            )
    return result


def exploration_statistics(
    db: Session,
    publications: list,
    *,
    scopus_id: str | None = None,
    linked_orders: dict | None = None,
) -> dict:
    """Publications deduped by canonical ID; global counts describe author slots.

    A subject (Scopus ID / lecturer) gets one exclusive bucket per publication.
    Global slot counts are explicitly a different denominator from publications.
    """
    pubs = list({p.id: p for p in publications}.values())
    ids = [p.id for p in pubs]
    sources, authors = load_sources(db, ids), load_authors(db, ids)
    categories, positions, years, source_types = Counter(), Counter(), Counter(), Counter()
    for pub in pubs:
        categories[publication_category(pub, sources[pub.id])] += 1
        # Source Type is a separate axis from Document Type: only a consistent statement
        # from the linked CSV rows counts; anything else stays UNKNOWN (never inferred).
        source_types[source_type(pub, sources[pub.id]) or "UNKNOWN"] += 1
        years[str(pub.year) if pub.year is not None else "UNKNOWN"] += 1
        slots = authors[pub.id]
        complete = complete_author_list(slots, sources[pub.id])
        if linked_orders is not None:
            positions[author_position(linked_orders.get(pub.id, []), slots, complete)] += 1
        elif scopus_id:
            positions[
                author_position(
                    [a.author_order for a in slots if a.scopus_id == scopus_id], slots, complete
                )
            ] += 1
        else:
            for author in slots:
                positions[author_position([author.author_order], slots, complete)] += 1
    return {
        "total_publications": len(pubs),
        "publication_categories": {k: categories[k] for k in CATEGORY_KEYS},
        "publication_count_by_year": dict(years),
        "source_types": dict(source_types),
        "author_positions": {k: positions[k] for k in POSITION_KEYS},
        "position_denominator": "PUBLICATIONS"
        if scopus_id or linked_orders is not None
        else "AUTHOR_SLOTS",
    }


_ESCAPES = {
    "\\": r"\textbackslash{}",
    "{": r"\{",
    "}": r"\}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def bib_escape(value: object) -> str:
    return "".join(_ESCAPES.get(c, c) for c in " ".join(str(value).split()))


# Conventional BibTeX field order (author, title, container, year, then locators and links).
BIBTEX_FIELD_ORDER = (
    "author", "title", "journal", "booktitle", "year",
    "volume", "number", "pages", "doi", "url",
)


def build_bibtex(publication: Publication, authors: list, sources: list) -> dict:
    category = publication_category(publication, sources)
    kind = {
        "JOURNAL_ARTICLE": "article",
        "CONFERENCE_PAPER": "inproceedings",
        "BOOK": "book",
        "BOOK_CHAPTER": "incollection",
    }.get(category, "misc")
    if category == "REVIEW" and source_type(publication, sources) == "journal":
        kind = "article"
    # Exact EID hash stays stable across metadata changes.
    key = "scopus_" + hashlib.sha256(publication.eid.encode("utf-8")).hexdigest()
    fields = {"title": publication.title}
    if publication.year is not None:
        fields["year"] = str(publication.year)
    # Raw publication display names, only when all source versions agree on names
    # and the IDs align with the complete canonical order. Never use lecturer names.
    name_basis = "UNAVAILABLE"
    if complete_author_list(authors, sources):
        name_lists = {_names_tuple(payload) for payload, _ in sources}
        if len(name_lists) == 1:
            names = next(iter(name_lists))
            fields["author"] = " and ".join("{" + bib_escape(n) + "}" for n in names)
            name_basis = "SOURCE_PUBLICATION_LITERAL_NAMES"
    for field, attr in (("volume", "volume"), ("number", "issue")):
        if cell(getattr(publication, attr)):
            fields[field] = getattr(publication, attr)
    if cell(publication.source_title):
        if kind == "article":
            fields["journal"] = publication.source_title
        elif kind in {"inproceedings", "incollection"}:
            fields["booktitle"] = publication.source_title
    if cell(publication.page_start):
        fields["pages"] = publication.page_start + (
            "--" + publication.page_end
            if cell(publication.page_end) and publication.page_end != publication.page_start
            else ""
        )
    from app.services.lecturer_dataset.known_publication_ingestion import normalize_doi_n0

    doi = normalize_doi_n0(publication.doi)
    if doi and re.fullmatch(r"10\.\d{4,9}/[^\s{}\\]+", doi):
        fields["doi"] = doi
        fields["url"] = "https://doi.org/" + doi
    lines = [f"@{kind}{{{key},"]
    lines.extend(
        f"  {field} = {{{fields[field] if field == 'author' else bib_escape(fields[field])}}},"
        for field in BIBTEX_FIELD_ORDER
        if field in fields
    )
    lines.append("}")
    return {
        "text": "\n".join(lines) + "\n",
        "citation_key": key,
        "entry_type": kind,
        "author_name_basis": name_basis,
        "filename": key + ".bib",
    }


def _names_tuple(payload: dict) -> tuple[str, ...]:
    return tuple(_parts(payload.get("Authors")))
