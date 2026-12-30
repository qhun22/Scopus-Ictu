"""Tiny RAG over the user guide: BM25 on accent-folded words and word pairs, no external index.

Vietnamese words are mostly two syllables ("nhập dữ liệu"), so adjacent-syllable pairs are
indexed as well as single syllables. Each guide section is split into short chunks; a section
scores by its best chunk, so one precise paragraph beats a long section that only mentions
the words in passing.
"""

from __future__ import annotations

import json
import math
import re
from collections import Counter
from functools import lru_cache
from pathlib import Path

from app.services.text_folding import fold_text

_KNOWLEDGE_DIR = Path(__file__).parent / "knowledge"
# guide.json is generated from the in-app Guide page; pages.json (hand-maintained) maps every
# menu page to its address and purpose, so "what/where is X" questions get the right page.
_KNOWLEDGE_FILES = ("pages.json", "faq.json", "guide.json")
_WORD = re.compile(r"[a-z0-9]+")
_ERROR_CODE = re.compile(r"\b[A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+\b")
_STOP = frozenset(
    "la va cua cho cac mot nhung trong khi voi de duoc co khong the nay do thi ma tu nao gi "
    "lam sao the and of to is in for on a an or how what where".split()
)
# Who is asking ("tôi/mình/tớ/bạn/em/cậu muốn…") says nothing about the topic on its own: a
# page that happens to say "mình" must not outrank the page the question is about. In pairs
# they still count ("bài của tôi", "hồ sơ của tôi").
_PRONOUNS = frozenset("toi minh ban em cau muon".split())
_K1, _B = 1.2, 0.75
_GENERIC_IDS = frozenset(
    {"overview", "roles", "page-guide", "page-home", "faq-system", "faq-system-en", "faq-roles",
     "faq-chatbot"}
)
_DEFINING_IDS = ("page-", "faq-")
_SYSTEM_IDS = frozenset({"faq-system", "faq-system-en", "overview"})
_WHY = ("tai sao", "vi sao", "ly do", "li do", "why", "de lam gi ma", "sao bat buoc",
        "sao phai", "sao lai", "sao khong")
_META_TERMS = frozenset(
    {"huong", "dan", "huong_dan", "guide", "trang", "web", "he", "thong", "he_thong",
     "giai", "thich", "giai_thich", "giup", "giup_to", "giup_minh", "to", "minh", "ban", "oi",
     "menu", "muc", "cho", "nao", "cho_nao", "tren", "tren_menu", "tac", "tac_dung",
     "chuc", "nang", "chuc_nang", "dung", "dung_de", "de_lam", "xu", "ly", "xu_ly", "duoc"}
)
_CHUNK_CHARS = 240
_HOW_TO = ("lam the nao", "lam sao", "cach ", "cac buoc", "how ", "how do")
_STEP = re.compile(r"^\s*(?:\d+[.)]\s|Cách |How to )")
_DEFINE = ("la gi", "de lam gi", "dung de", "o dau", "nghia la", "tai sao", "vi sao",
           "duoc khong", "what is", "where", "why")


def _terms(text: str) -> list[str]:
    words = _WORD.findall(fold_text(text))
    singles = [w for w in words if w not in _STOP and w not in _PRONOUNS and len(w) > 1]
    pairs = [f"{a}_{b}" for a, b in zip(words, words[1:], strict=False)
             if a not in _STOP or b not in _STOP]
    return singles + pairs


def _chunks(section: dict) -> list[str]:
    lines = [ln for ln in section["text"].split("\n") if ln.strip()]
    out, buf = [], ""
    for line in lines:
        if buf and len(buf) + len(line) > _CHUNK_CHARS:
            out.append(buf)
            buf = ""
        buf = f"{buf}\n{line}" if buf else line
    if buf:
        out.append(buf)
    return [f"{section['title']}\n{c}" for c in out] or [section["title"]]


@lru_cache(maxsize=1)
def _load() -> dict[str, list[dict]]:
    merged: dict[str, list[dict]] = {"vi": [], "en": []}
    for name in _KNOWLEDGE_FILES:
        try:
            data = json.loads((_KNOWLEDGE_DIR / name).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for lang in merged:
            merged[lang] += data.get(lang, [])
    return merged


@lru_cache(maxsize=1)
def _admin_sections() -> dict[str, list[dict]]:
    return json.loads((_KNOWLEDGE_DIR / "admin.json").read_text(encoding="utf-8"))


@lru_cache(maxsize=4)
def _index(
    locale: str, include_admin: bool,
) -> tuple[list[tuple[dict, str, Counter, int]], Counter, float]:
    rows = []
    sections = _load().get(locale, [])
    if include_admin:
        sections = sections + _admin_sections().get(locale, [])
    for section in sections:
        for chunk in _chunks(section):
            terms = _terms(chunk)
            passage = chunk.split("\n", 1)[-1]
            rows.append((section, passage, Counter(terms), len(terms)))
    df: Counter = Counter(t for *_, counts, _ in rows for t in counts)
    avg = (sum(n for *_, n in rows) / len(rows)) if rows else 1.0
    return rows, df, avg


_LETTERS = "abcdefghijklmnopqrstuvwxyz"
# Phrases people type about this system, added to the knowledge-base vocabulary.
_EXTRA_PHRASES = (
    "dang nhap", "dang ky", "tai khoan", "mat khau", "doi sanh", "chuan hoa", "gioi thieu",
    "danh sach", "giang vien", "cong bo", "bai bao", "tac gia", "don vi", "du lieu", "he thong",
    "trich dan", "de xuat", "nhap du lieu", "lich su", "nhat ky", "bao loi", "lien ket",
    "so lieu", "tong quan", "xuat file", "tim kiem", "tra cuu", "huong dan", "sao luu",
)


@lru_cache(maxsize=1)
def _vocabulary() -> tuple[frozenset[str], Counter]:
    words: set[str] = set()
    pairs: Counter = Counter()
    texts = [s["title"] + "\n" + s["text"] for lang in _load().values() for s in lang]
    texts += [p for p in _EXTRA_PHRASES for _ in range(3)]  # common phrases count as frequent
    for text in texts:
        tokens = _WORD.findall(fold_text(text))
        words.update(tokens)
        pairs.update(zip(tokens, tokens[1:], strict=False))
    return frozenset(words), pairs


def _near(word: str, known: frozenset[str]) -> set[str]:
    """One letter added/dropped at either end (the usual Vietnamese slip: "dan"/"dang",
    "san"/"sanh", "hieu"/"thieu"); any single edit for a word we have never seen."""

    out = {word[1:], word[:-1]} | {c + word for c in _LETTERS} | {word + c for c in _LETTERS}
    if word not in known:
        splits = [(word[:i], word[i:]) for i in range(len(word) + 1)]
        out |= {x + y[1:] for x, y in splits if y}
        out |= {x + c + y[1:] for x, y in splits if y for c in _LETTERS}
        out |= {x + c + y for x, y in splits for c in _LETTERS}
    return {w for w in out if len(w) >= 2}


def correct_typos(text: str) -> str:
    """Fold ``text`` and fix one-letter typos using the system's own word pairs
    ("đăn nhập" -> "dang nhap", "đối sán" -> "doi sanh", "danh sác" -> "danh sach").

    A pair is changed only when it is unknown and the fix is a pair the knowledge base uses at
    least twice. Capitalised words (names: "Nguyễn Văn An") are never changed.
    """

    words, pairs = _vocabulary()
    tokens: list[str] = []
    frozen: list[bool] = []
    for raw in text.split():
        for tok in _WORD.findall(fold_text(raw)):
            tokens.append(tok)
            frozen.append(raw[:1].isupper())
    for i in range(len(tokens) - 1):
        a, b = tokens[i], tokens[i + 1]
        if pairs[(a, b)] or len(a) < 2 or len(b) < 2:
            continue
        # A word that already forms a known pair with its other neighbour is not a typo
        # ("hướng dẫn nhập": "dan" belongs to "huong dan"); very short words are left alone.
        keep_a = frozen[i] or len(a) < 3 or (i > 0 and pairs[(tokens[i - 1], a)] > 0)
        keep_b = frozen[i + 1] or len(b) < 3 or (
            i + 2 < len(tokens) and pairs[(b, tokens[i + 2])] > 0
        )
        best, best_count = None, 1
        if not keep_a:
            for c in _near(a, words):
                if pairs[(c, b)] > best_count:
                    best, best_count = (c, b), pairs[(c, b)]
        if not keep_b:
            for c in _near(b, words):
                if pairs[(a, c)] > best_count:
                    best, best_count = (a, c), pairs[(a, c)]
        if best:
            tokens[i], tokens[i + 1] = best
    return " ".join(tokens)


def _names_the_page(section: dict, folded_query: str) -> bool:
    """True when the page's own name ("Hồ sơ cá nhân" → "ho so") appears in the question."""
    words = fold_text(re.sub(r"\(.*?\)", " ", section.get("title", ""))).split()
    words = [w for w in words if w not in ("trang", "page")]
    return any(f" {a} {b} " in f" {folded_query} " for a, b in zip(words, words[1:], strict=False))


def _rank(query: str, locale: str, *, include_admin: bool = False) -> list[tuple[float, dict, str]]:
    """Every section's best-passage score for ``query`` (no role filter), highest first."""

    rows, df, avg = _index("en" if locale == "en" else "vi", include_admin)
    codes = set(_ERROR_CODE.findall(query.upper())) if include_admin else set()
    q_terms = set(_terms(correct_typos(query)))
    # "hướng dẫn X" / "guide to X" is about X, not about the Guide page itself.
    topic = q_terms - _META_TERMS
    # Keep the generic words when nothing else is left ("hệ thống này làm gì").
    about_system = len(topic) < 2
    if not about_system and len(topic) < len(q_terms):
        q_terms = topic
    if not q_terms or not rows:
        return []
    n = len(rows)
    folded_query = fold_text(query) + " "
    how_to = any(k in folded_query for k in _HOW_TO)
    defining = not how_to and any(k in folded_query for k in _DEFINE)
    why = any(k in folded_query for k in _WHY)
    # "(khách) có tìm/tra cứu/xem … được không", "có thể tìm …": asking what one is allowed to do.
    # "không đăng nhập được" is a login problem, not "without logging in".
    login_problem = bool(re.search(r"(?:khong|chua) dang nhap (?:duoc|uoc|dc|vao)", folded_query))
    about_a_page = any(k in folded_query for k in (
        "trang ", "muc ", "giai thich", "la gi", "dung de", "chuc nang", "lam duoc nhung gi",
        "o dau", "cho nao", "vao dau",
    ))
    can_i = not login_problem and not about_a_page and bool(
        re.search(r"\b(?:tra cuu|tim|xem|kiem)\b.*\bduoc\b", folded_query)
        or re.search(r"\bco the (?:tra cuu|tim|xem|kiem)\b", folded_query)
        or any(k in folded_query for k in (
            "chua dang nhap", "khong dang nhap", "khach", "khong phai giang vien",
            "chua co tai khoan", "khong co tai khoan",
        ))
    )
    asks_view = bool(
        re.search(r"\b(?:tra cuu|tim|xem|kiem|search|view|browse)\b", folded_query)
    ) and not any(
        k in folded_query
        for k in ("bao loi", "duyet", "xuat", "nhap du lieu", "sua ", "thu hoi", "report")
    )
    where = any(k in folded_query for k in ("o dau", "vao dau", "cho nao", "where"))
    # "Công bố của tôi có chức năng gì": what a page is for is told by the page itself.
    page_purpose = any(k in folded_query for k in ("chuc nang", "tac dung", "de lam gi"))
    wants_to = any(k in f" {folded_query}" for k in (" muon ", " can ", " want ", " need "))
    best: dict[str, tuple[float, dict, str]] = {}
    for section, passage, counts, length in rows:
        score = 0.0
        for t in q_terms:
            tf = counts.get(t, 0)
            if tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf * (_K1 + 1) / (tf + _K1 * (1 - _B + _B * length / avg))
        if codes.intersection(section.get("codes", [])):
            score += 100
        if include_admin and any(
            f" {keyword} " in f" {folded_query} " for keyword in section.get("keywords", [])
        ):
            score += 12
        # "khách có xem/tìm … được không" is answered by what guests MAY do; "khách có báo lỗi /
        # duyệt / xuất … được không" by what they may NOT do (otherwise both got "Có nhé!").
        if can_i and section["id"] == ("faq-guest" if asks_view else "faq-guest-limits"):
            score *= 2.5
        elif not can_i and section["id"] == "faq-guest-limits":
            # It lists every action a guest cannot do ("không báo lỗi, không duyệt…"), so it
            # matches almost any action word. Outside a question about guests it must not
            # outrank the page that actually does the action ("em muốn báo lỗi" → Báo lỗi).
            score *= 0.3
        if why and (
            section["id"].startswith("faq-why")
            or fold_text(section["title"]).startswith(("vi sao", "tai sao"))
        ):
            score *= 1.6  # "why ..." is answered by the reasons, not by a page description
        if about_system and section["id"] in _SYSTEM_IDS:
            score = score * 3 + 1
        if how_to and _STEP.match(passage):
            score *= 1.25  # "how do I ..." is answered by numbered steps, not by an overview
        elif defining and not _STEP.match(passage) and section["id"].startswith(_DEFINING_IDS):
            score *= 1.3  # "what/where/why is X" is answered by a page or FAQ description
        if where and section["id"].startswith("page-"):
            score *= 1.4  # "where do I ..." is answered by the page that does it
        if page_purpose and section["id"].startswith("page-"):
            score *= 1.2
        names_page = section["id"].startswith("page-") and _names_the_page(section, folded_query)
        if wants_to and names_page:
            # "tôi muốn sửa hồ sơ" / "muốn gửi báo lỗi": a request that names a page's own
            # subject goes to that page, not to the roles overview or a page that mentions it.
            score *= 1.3
        if score > best.get(section["id"], (0.0,))[0]:
            best[section["id"]] = (score, section, passage)
    return sorted(best.values(), key=lambda x: x[0], reverse=True)


_EXCERPT_CHARS = 700


def _excerpt(section: dict, passage: str) -> str:
    """The matching passage plus the lines that follow it, up to about 700 characters.

    Enough for a complete answer (all the steps of a procedure, the whole FAQ answer) without
    sending the full section.
    """

    lines = [ln for ln in section["text"].split("\n") if ln.strip()]
    first = passage.split("\n", 1)[0].strip()
    start = next((i for i, ln in enumerate(lines) if ln.strip() == first), 0)
    out: list[str] = []
    size = 0
    for line in lines[start:]:
        if out and size + len(line) > _EXCERPT_CHARS:
            break
        if out and line.startswith(("Cách ", "How to ")):
            break  # the next line is a different how-to, not part of this answer
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


# Entries that answer the same question from two angles (a page and its guide/FAQ text).
_RELATED = (
    {"faq-system", "faq-system-en", "overview"},
    {"faq-roles", "roles"},
    {"page-imports", "workflow", "faq-why-lecturers-first", "faq-duplicate-import"},
    {"page-publications-data", "faq-normalize", "faq-why-normalize"},
    {"page-affiliations", "faq-why-affiliation-first"},
    {"page-matching", "faq-matching", "faq-no-auto"},
    {"page-reviews", "reviewer", "recover", "faq-why-reason"},
    {"page-lecturers", "faq-why-duplicate-profiles"},
    {"page-guide", "faq-chatbot"},
    {"page-identity", "faq-identity-link", "faq-scopus-id", "faq-why-one-id-one-lecturer",
     "faq-why-no-link"},
    {"page-publications", "faq-export", "export"},
    {"faq-guest", "page-publications", "page-search", "roles", "faq-roles"},
    {"faq-guest-limits", "page-report-issue", "faq-roles", "roles"},
    {"page-my-publications", "lecturer", "faq-missing-publication"},
    {"page-report-issue", "faq-wrong-data"},
    {"backup", "faq-history"},
)


def _same_topic(a: str, b: str) -> bool:
    return any(a in group and b in group for group in _RELATED)


def confident_match(query: str, *, role: str, locale: str) -> bool:
    """True when one guide entry clearly answers ``query`` (strong score, clear winner).

    Measured on the Vietnamese question battery: clear single answers score >= 14 and beat
    the runner-up by >= 30%; vaguer or two-sided questions fall below and go to the LLM.
    """

    ranked = [
        r for r in _rank(query, locale, include_admin=role == "ADMIN") if role in r[1]["roles"]
    ]
    if not ranked:
        return False
    top = ranked[0][0]
    runner_up = ranked[1][0] if len(ranked) > 1 else 0.0
    ratio = top / runner_up if runner_up else float("inf")
    if len(ranked) > 1 and _same_topic(ranked[0][1]["id"], ranked[1][1]["id"]) and top >= 11.0:
        return True  # the two best entries describe the same thing (page + its guide section)
    # A very strong match only needs a small lead; a moderate one needs a clear lead.
    return any(
        top >= floor and ratio >= lead
        for floor, lead in ((25.0, 1.1), (20.0, 1.15), (14.0, 1.3), (13.0, 1.5))
    )


def search_guide(query: str, *, role: str, locale: str, limit: int = 3) -> list[dict]:
    """Best guide sections for ``query`` that ``role`` may see (GUEST for anonymous)."""

    ranked = [
        r for r in _rank(query, locale, include_admin=role == "ADMIN") if role in r[1]["roles"]
    ][:limit]
    return [
        {
            "id": s["id"],
            "title": s["title"],
            "path": s.get("path"),
            "best_passage": p,
            "excerpt": _excerpt(s, p),
            "text": s["text"][:1800],
        }
        for _, s, p in ranked
    ]


# The question is "about another role" when the best match the caller may NOT see clearly
# beats the best match they may see. Only the owning roles are reported, never the content.
def _plain_title(title: str) -> str:
    """"Trang Báo lỗi (báo sai …)" → "Báo lỗi": the name a reader sees in the menu."""

    return re.sub(r"^Trang\s+", "", re.sub(r"\s*\(.*?\)\s*$", "", title))


def restriction_for(query: str, *, role: str, locale: str) -> dict | None:
    """When the best match belongs to roles the caller does not have, say whose it is.

    Returns the owning roles and, if one fits, a page the caller *may* use instead.
    The restricted content itself is never returned.
    """

    ranked = _rank(query, locale, include_admin=role == "ADMIN")
    if not ranked:
        return None
    top_score, top_section, _ = ranked[0]
    if role in top_section["roles"]:
        return None
    # Overview-style sections mention everything in passing; they must not "win" a question
    # that is really about another role's task.
    mine = [
        (score, s) for score, s, _ in ranked if role in s["roles"] and s["id"] not in _GENERIC_IDS
    ]
    # A public concept answer ("đối sánh là gì") is better than "this page is for admins".
    # "em muốn báo lỗi dữ liệu" asks to *do* something; a loosely related FAQ is not the answer.
    wants_task = "muon" in _WORD.findall(fold_text(query))
    floor = 0.8 if wants_task else 0.6
    if any(s["id"].startswith("faq-") and score >= top_score * floor for score, s in mine):
        return None
    # Near tie, or the caller has a page of the same name (e.g. each role's own "Báo lỗi"):
    # the question is theirs to ask, so answer from what they may see.
    if mine and (
        mine[0][0] >= top_score * 0.85
        or any(_plain_title(s["title"]) == _plain_title(top_section["title"]) for _, s in mine)
    ):
        return None
    # Pages with the same name for different roles (lecturers *send* "Báo lỗi", staff *handle*
    # it): someone outside both is pointed at the one with the fewest privileges.
    for score, s, _ in ranked[1:]:
        if score < top_score * 0.6:
            break
        if (
            s["id"].startswith("page-")
            and _plain_title(s["title"]) == _plain_title(top_section["title"])
            and "LECTURER" in s["roles"]
            and "LECTURER" not in top_section["roles"]
        ):
            top_section = s
            break
    alternative = next(
        (
            {"title": s["title"], "path": s["path"]}
            for score, s in mine
            if s.get("path") and score >= top_score * 0.35
        ),
        None,
    )
    topic = _plain_title(top_section["title"])
    return {
        "allowed_roles": [r for r in top_section["roles"] if r != "GUEST"],
        "topic": topic if top_section["id"].startswith("page-") else None,
        "alternative": alternative,
    }
