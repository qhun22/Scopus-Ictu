"""Conservative position, source separation and BibTeX escaping contracts."""

from types import SimpleNamespace as NS

import pytest

from app.services.publication_exploration import (
    author_position,
    bib_escape,
    build_bibtex,
    complete_author_list,
    keywords,
    publication_category,
    supplement,
)


def pub(**kw):
    return NS(
        **{
            "eid": "2-s2.0-900",
            "document_type": "Article",
            "source_title": "Journal X",
            "title": "Tiếng Việt & {A} 50% # $ _ \\ ~ ^",
            "year": 2026,
            "doi": None,
            "volume": None,
            "issue": None,
            "page_start": None,
            "page_end": None,
            **kw,
        }
    )


def slots(count):
    return [
        NS(author_order=n, scopus_id=str(n), preferred_name=f"Global name {n}")
        for n in range(1, count + 1)
    ]


def source(count=3, **kw):
    return [
        (
            {
                "Authors": "; ".join(["Nguyễn, Văn A", "Group & Co", "Lê, Thị C"][:count]),
                "Author(s) ID": "; ".join(str(n) for n in range(1, count + 1)),
                "Source Type": "Journal",
                "Source title": "Journal X",
                **kw,
            },
            None,
        )
    ]


@pytest.mark.parametrize(
    "value,expected",
    [
        (None, []),
        (" ; \n", []),
        ("Đối sánh; ĐỐI SÁNH; data, science\nUnicode", ["Đối sánh", "data, science", "Unicode"]),
        ("Cafe\u0301; Café", ["Café"]),
    ],
)
def test_keywords(value, expected):
    assert keywords(value) == expected


def test_versions_never_merge_types_or_overwrite():
    result = supplement(
        [
            ({"Author Keywords": "A; A", "Index Keywords": "B", "Abstract": "One"}, None),
            ({"Author Keywords": "C", "Abstract": "Two"}, None),
        ]
    )
    assert result["has_differences"]
    assert result["versions"][0]["author_keywords"] == ["A"]
    assert result["versions"][0]["index_keywords"] == ["B"]
    assert result["versions"][1]["abstract"] == "Two"


@pytest.mark.parametrize(
    "orders,count,complete,expected",
    [
        ([1], 1, True, "SINGLE_AUTHOR"),
        ([1], 3, True, "FIRST_AUTHOR"),
        ([2], 3, True, "MIDDLE_AUTHOR"),
        ([3], 3, True, "LAST_AUTHOR"),
        ([1, 3], 3, True, "AMBIGUOUS"),
        ([2], 3, False, "UNKNOWN"),
        ([1], 1, False, "FIRST_AUTHOR"),
        ([], 0, False, "UNKNOWN"),
    ],
)
def test_exclusive_position(orders, count, complete, expected):
    assert author_position(orders, slots(count), complete) == expected


@pytest.mark.parametrize(
    "changes", [{"Authors": "A; et al."}, {"Author(s) ID": "1;2"}, {"Authors": ""}]
)
def test_incomplete_source_cannot_establish_last(changes):
    assert not complete_author_list(slots(3), source(**changes))


def test_changed_author_list_and_gaps_fail_closed():
    assert not complete_author_list(
        slots(3), source(Authors="A;;B;C", **{"Author(s) ID": "1;;2;3"})
    )
    assert not complete_author_list(slots(3), source() + source(**{"Author(s) ID": "1;3;2"}))
    values = slots(3)
    values[2].author_order = 5
    assert not complete_author_list(values, source())


@pytest.mark.parametrize(
    "dtype,stype,expected,entry",
    [
        ("Article", "Journal", "JOURNAL_ARTICLE", "article"),
        ("Article", "Conference Proceeding", "ARTICLE_UNSPECIFIED", "misc"),
        ("Conference Paper", "Conference Proceeding", "CONFERENCE_PAPER", "inproceedings"),
        ("Review", "Journal", "REVIEW", "article"),
        ("Book", "Book", "BOOK", "book"),
        ("Book Chapter", "Book", "BOOK_CHAPTER", "incollection"),
        (None, "", "OTHER_UNKNOWN", "misc"),
    ],
)
def test_category_and_bibtex_type(dtype, stype, expected, entry):
    p = pub(document_type=dtype)
    s = source(**{"Source Type": stype})
    assert publication_category(p, s) == expected
    assert build_bibtex(p, slots(3), s)["entry_type"] == entry


def test_bibtex_literals_special_chars_order_and_stable_key():
    bib = build_bibtex(pub(doi="https://doi.org/10.1000/ABC"), slots(3), source())
    text = bib["text"]
    assert r"Tiếng Việt \& \{A\} 50\% \# \$ \_ \textbackslash{}" in text
    assert "{Nguyễn, Văn A} and {Group \\& Co} and {Lê, Thị C}" in text
    assert "Global name" not in text
    assert "10.1000/abc" in text
    assert (
        bib["citation_key"]
        == build_bibtex(pub(title="Changed"), slots(3), source())["citation_key"]
    )
    assert (
        bib["citation_key"]
        != build_bibtex(pub(eid="2_s2.0-900"), slots(3), source())["citation_key"]
    )


@pytest.mark.parametrize(
    ("dtype", "stype", "expected_order"),
    [
        ("Conference Paper", "Conference Proceeding",
         ["author", "title", "booktitle", "year", "volume", "number", "pages", "doi", "url"]),
        ("Article", "Journal",
         ["author", "title", "journal", "year", "volume", "number", "pages", "doi", "url"]),
    ],
)
def test_bibtex_fields_follow_conventional_order(dtype, stype, expected_order):
    p = pub(
        document_type=dtype, doi="10.1000/abc", volume="12", issue="3",
        page_start="1", page_end="9",
    )
    text = build_bibtex(p, slots(3), source(**{"Source Type": stype}))["text"]
    order = [line.split(" =", 1)[0].strip() for line in text.splitlines()[1:-1]]
    assert order == expected_order


def test_missing_optional_and_inconsistent_names_are_omitted():
    bib = build_bibtex(pub(doi="not a DOI"), slots(3), source() + source(Authors="A;B;C"))
    assert bib["author_name_basis"] == "UNAVAILABLE"
    assert all(
        f"  {key} =" not in bib["text"]
        for key in ("author", "doi", "pages", "publisher", "volume", "number")
    )
    assert bib_escape("A\nB") == "A B"
