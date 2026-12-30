"""Is a review reason a real justification, or only a formality?

Used where a reason has to carry an approval: an ACCEPT that the D-2 policy
requires a reason for, a re-approval after a revocation, and the manual
"Gán ID Scopus". A reason such as "ok", "đồng ý", "đã kiểm tra" or a keyboard
mash records nothing a later reader can check, so it is refused.

This is a first filter, not the control itself: free text can always be
padded. Inside a homonym group the real control is the structured identity
basis (see ``identity_basis``), which the server verifies.
"""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from collections.abc import Iterable

# Words that only say "yes" or "I looked", in Vietnamese (folded, no diacritics)
# and English. A reason made only of these says nothing.
_FILLER = frozenset("""
ok oke okay okie oki okela k kk yes yeah yep y ye
dong duyet chap nhan xac minh kiem tra doi chieu xem roi da dung chinh xac hop le
dong y nhat tri thong qua xong done fine good great correct right true valid
accept accepted approve approved agree agreed confirm confirmed checked check verified verify
reviewed review looks seems same match matched matches
la co thi va cua cho nay do the a an is it this that of and to
ly do lydo reason note ghi chu nhu tren theo de xuat goi y he thong system suggestion suggested
test testing abc xyz asdf qwerty na none null khong gi nothing
""".split())

# Words that only restate the weak signals a reason is meant to go beyond:
# the same name, the same institution. A reason made only of these (plus filler)
# does not tell two namesakes apart.
_NAME_OR_UNIT = frozenset("""
trung ten cung ho giong ictu dai hoc truong khoa vien bo mon don vi cntt tt cong nghe thong tin
truyen thong thai nguyen tnu name same similar university institution affiliation unit
giang vien lecturer author tac gia
""".split())

_KEYBOARD_ROWS = ("qwertyuiop", "asdfghjkl", "zxcvbnm", "1234567890")
_VOWELS = set("aeiouy")
_MIN_CONTENT_WORDS = 4

PROBLEM_EMPTY = "EMPTY"
PROBLEM_PLACEHOLDER = "PLACEHOLDER"
PROBLEM_TOO_SHORT = "TOO_SHORT"
PROBLEM_NAME_OR_UNIT_ONLY = "NAME_OR_UNIT_ONLY"
PROBLEM_GIBBERISH = "GIBBERISH"
PROBLEM_REPETITIVE = "REPETITIVE"


# A cited source (URL, e-mail, DOI, ORCID, Scopus EID) is content, not a word to spell-check:
# each one counts once, and its pieces ("https", "doi", "orcid"...) are never read as gibberish.
_REFERENCE_RE = re.compile(
    r"https?://\S+|www\.\S+"
    r"|[\w.+-]+@[\w-]+(?:\.[\w-]+)+"
    r"|\b10\.\d{4,9}/\S+"
    r"|\b\d{4}-\d{4}-\d{4}-\d{3}[\dXx]\b"
    r"|\b2-s2\.0-\d+\b",
    re.IGNORECASE,
)


def fold(text: str) -> str:
    text = text.replace("đ", "d").replace("Đ", "D")
    text = unicodedata.normalize("NFKD", text)
    return "".join(ch for ch in text if not unicodedata.combining(ch)).casefold()


def _tokens(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", fold(text))


def _looks_like_mash(token: str) -> bool:
    if any(ch.isdigit() for ch in token):
        return False
    if len(token) >= 4 and any(
        token[i:i + 4] in row or token[i:i + 4][::-1] in row
        for row in _KEYBOARD_ROWS for i in range(len(token) - 3)
    ):
        return True
    return bool(re.search(r"[^aeiouy]{5,}", token))


def assess_reason(
    reason: str | None, *, ignore_names: Iterable[str | None] = ()
) -> tuple[str, ...]:
    """Return the problems found; an empty tuple means the reason is acceptable.

    ``ignore_names`` (the lecturer's and the Scopus author's names) are not counted
    as content: repeating the name that matched is not a justification.
    """

    if reason is None or not reason.strip():
        return (PROBLEM_EMPTY,)
    references = {ref.rstrip(".,;)").casefold() for ref in _REFERENCE_RE.findall(reason)}
    tokens = _tokens(_REFERENCE_RE.sub(" ", reason)) + [f"ref{i}" for i in range(len(references))]
    name_tokens = {t for name in ignore_names if name for t in _tokens(name)}
    meaningful = [t for t in tokens if (len(t) >= 2 or t.isdigit()) and t not in _FILLER]
    if not meaningful:
        return (PROBLEM_PLACEHOLDER,)
    content = [t for t in meaningful if t not in name_tokens]
    problems: list[str] = []
    if not content or all(t in _NAME_OR_UNIT for t in content):
        problems.append(PROBLEM_NAME_OR_UNIT_ONLY)
    alpha = [t for t in content if not any(ch.isdigit() for ch in t)]
    if any(_looks_like_mash(t) for t in alpha) or (
        len(alpha) >= 3 and sum(1 for t in alpha if not set(t) & _VOWELS) * 3 > len(alpha)
    ):
        problems.append(PROBLEM_GIBBERISH)
    if content:
        top = Counter(content).most_common(1)[0][1]
        if len(content) >= 3 and top * 2 > len(content):
            problems.append(PROBLEM_REPETITIVE)
    if len(set(content)) < _MIN_CONTENT_WORDS:
        problems.append(PROBLEM_TOO_SHORT)
    return tuple(problems)


__all__ = [
    "PROBLEM_EMPTY",
    "PROBLEM_GIBBERISH",
    "PROBLEM_NAME_OR_UNIT_ONLY",
    "PROBLEM_PLACEHOLDER",
    "PROBLEM_REPETITIVE",
    "PROBLEM_TOO_SHORT",
    "assess_reason",
    "fold",
]
