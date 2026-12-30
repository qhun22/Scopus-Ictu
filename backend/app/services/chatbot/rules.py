"""Rule-based question routing and plain-language answers (no language model involved).

Two uses:
* ``CHATBOT_PROVIDER=mock`` — the whole chatbot runs on these rules (development, tests, demo
  without an API key);
* with a real LLM provider — questions the rules answer with certainty ("how many ...",
  "who am I", a publication by EID, my own publications) are served here first, so the LLM is
  only called for the questions that need language understanding.

``route`` decides which read-only tool answers a question; ``render`` turns that tool's result
into text for an ordinary user. Rendering is Vietnamese (the system's primary language).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from app.services.chatbot.knowledge import _rank, correct_typos
from app.services.text_folding import fold_text

_KNOWLEDGE_MATCH = 8.0

_DOMAIN = (
    "scopus", "cong bo", "tac gia", "giang vien", "eid", "orcid", "trich dan", "duyet",
    "doi sanh", "chuan hoa", "nhap", "csv", "json", "ictu", "huong dan", "he thong",
    "publication", "author", "lecturer", "paper", "review", "import", "guide", "so lieu",
    "thong ke", "tai khoan", "vai tro", "don vi", "affiliation", "trang", "menu", "chuc nang",
    "web", "sao luu", "khoi phuc", "co so du lieu", "nhat ky", "bao loi", "ho so", "admin",
    "quan tri", "chuc vu", "dang nhap", "bai bao", "tap chi", "de xuat", "lien ket", "xuat",
    "dang xuat", "mat khau", "phan quyen", "quyen", "du lieu", "chatbot", "tro ly",
    "dashboard", "cac bai", "bai ve", "nghien cuu", " gv ", "ghep", "muc dich",
    "truong minh", "truong ta", "truong em", "menu", "phan mem", "ung dung", "ban la ai",
    "ban giup", "bot nay", "bot oi", "sopus", "scopu", "tieng anh", "ngon ngu giao dien",
    "system", "website", "this site", "lecturers", "publications", "proposal", "approve",
    "upload", "my role", "chua dang nhap", "khach",
)
# Clearly unrelated requests; refused even if a word overlaps with the knowledge base.
_OFF_TOPIC = (
    "dich cau", "dich sang", "dich giup", "bong da", "thoi tiet", "nau ", "cong thuc nau",
    "gia vang", "bai tho", "truyen cuoi", "ke chuyen", "code python", "viet code", "lap trinh",
    "phuong trinh", "bai tap toan", "lam bai tap", "tong thong", "thu do", "chung khoan",
    "tu van mua", "viet email", "viet thu", "tom tat truyen", "lich thi", "bai hat", "phim ",
    "game", "chatgpt", "gemini la gi", "co gi choi", "du lich", "nguoi yeu", "ban gai",
    "hoc tieng anh", "giam can", "xem phim", "nghe nhac", "an com", "bao nhieu tuoi",
    "hat cho", "vo dich", "ca si", "noi chuyen di",
    "tinh cam",
    "ban trai", "choi lien quan", "game lien quan", "banh flan", "an gi ngon",
)
# "About the app" wording: the question is about a page/feature, not a data lookup.
_ABOUT_APP = (
    "la gi", "dung de", "dung lam gi", "de lam gi", "chuc nang", "giai thich", "lam duoc",
    "muc ", "tren menu", "cho nao", "tac dung", "khac gi", "bam vao dau", "cac buoc", "kieu gi",
    "co the co", "co the ", "co duoc",
    "giup duoc", "o dau", "trang ", "huong dan", "lam sao", "lam the nao", "the nao", "cach ",
    "de nghi", "bao sai", "tai ve", "tai danh sach", "nghia la", "y nghia", "tu dau",
    "lay o dau", "lay tu",
)
_ABOUT_PAGE = (
    "trang ", "muc ", "tren menu", "cho nao", "tac dung", "khac gi", "bam vao dau",
    "cac buoc", "kieu gi", "vao dau", "thia nao", "ntn", "bi nham", "bi sai", "sai thi",
    "nham thi", "thieu thi", "sua lai", "dung de", "dung lam gi", "de lam gi", "chuc nang",
    # "... được không" at the end is usually just polite ("số trích dẫn của tôi được không").
    "lam duoc", "co the ", "co duoc",
    "giup duoc",
    "giai thich", "o dau", "lam sao", "lam the nao", "cach ", "huong dan", "de nghi", "bao sai",
    "tai ve", "tai danh sach",
)
# Phrases that are always about the asker's own account.
_ME_STRONG = (
    "vai tro cua toi", "vai tro cua to", "vai tro cua minh", "quyen cua toi", "quyen cua to",
    "quyen cua minh", "tai khoan cua toi", "tai khoan cua to", "tai khoan cua minh", "toi la ai",
    "to la ai", "minh la ai",
)
# Unambiguous count wording (as opposed to "thống kê"/"tổng quan", which also name pages).
_STRONG_COUNT = re.compile(
    r"bao nhieu|\bbn\b|so luong|tong so|tong cong|how many|\bdem\b|phan bo .*theo|"
    r"\bmay (cong bo|bai|tac gia|giang vien|gv|de xuat|cap|lien ket|id)|"
    # "hồ sơ giảng viên" also contains "so giang vien": not a count.
    r"(?<!ho )\bso (cong bo|bai|tac gia|giang vien|gv|de xuat|lien ket|id|trich dan)"
)
_GUIDE = (
    "la gi", "o dau", "trang nao", "de lam gi", "dung de", "dung lam gi", "nghia la",
    "chuc nang", "huong dan", "lam sao", "lam the nao", "the nao", "ra sao", "cach ",
    "tai sao", "vi sao", "co the", "duoc khong", "what is", "where", "how do", "how to", "why",
)
_ME = (
    "toi la", "to la", "minh la", "em la", "vai tro cua", "tai khoan cua", "quyen cua",
    "chuc vu cua", "toi co phai", "to co phai", "minh co phai", "toi dang dang nhap",
    "dang giu chuc vu", "toi co quyen", "to co quyen", "minh co quyen", "who am i", "my role",
    "my account",
)
_MINE = (
    "cua toi", "cua to", "cua minh", "cua em", "toi co", "to co", "minh co", "em co", "toi duoc",
    "to duoc", "minh duoc", "em duoc", " my ",
)
_COUNT = (
    "bao nhieu", "so luong", "tong so", "tong cong", "thong ke", "so lieu", "tong quan",
    "how many", "count", "dem ",
)
_LIST = ("liet ke", "danh sach", "moi nhat", "gan day", "list ", "latest", "nao moi",
         "bao moi", "bo moi", "moi cap nhat", "moi them")
_SEARCH = ("tim ", "tim kiem", "tra cuu ", "kiem ", "search", "find ")
_POLITE_TAIL = r"(?:\s+(?:ạ|a|nhé|nhe|vậy|vay|nhỉ|nhi|thế|the|đi|di))*"
_WHERE = ("o dau", "trang nao", "where")
# Words dropped from a search phrase so only the actual keyword is searched.
_SEARCH_NOISE = re.compile(
    r"\b(tìm kiếm|tìm|tra cứu|kiếm|search|find|cho tôi|cho tớ|cho mình|giúp tôi|giúp tớ|"
    r"giúp mình|giúp|các|những|công bố|bài báo|tác giả|giảng viên|về|có tên|tên là|tên|"
    r"liên quan đến|liên quan tới|liên quan|trong hệ thống|hệ thống|của|với|nhé|ạ|đi)\b",
    re.IGNORECASE,
)
# Words that ask about permission/ability, never a search topic.
_QUESTION_WORDS = frozenset(
    "chua dang nhap co duoc khong hay the ko k nao gi sao vay a nhe roi khach minh toi to em "
    "ban xem dung can phai".split()
)


def _only_question_words(keyword: str) -> bool:
    return all(w in _QUESTION_WORDS for w in fold_text(keyword).split())


# The same noise list without accents, so "tim kiem cong bo iot" also leaves just "iot".
_SEARCH_NOISE_FOLDED = re.compile(
    r"\b(" + "|".join(
        re.escape(fold_text(w)) for w in _SEARCH_NOISE.pattern[3:-3].split("|")
    ) + r"|muon|hoi|kiem)\b"
)


def _search_subject(text: str) -> str:
    """What is left to search for once search verbs, generic nouns and question words go."""

    left = _SEARCH_NOISE_FOLDED.sub(" ", re.sub(r"[^\w\s]", " ", fold_text(text)))
    return " ".join(
        w for w in left.split() if w not in _QUESTION_WORDS and w not in _ASKER_WORDS
    )


# Who is asking ("khách vãng lai", "chưa có tài khoản", "liệu …") is never the search subject.
_ASKER_WORDS = frozenset("tai khoan vang lai lieu phai".split())


def _asks_permission(q: str) -> bool:
    """"(chưa đăng nhập / khách) có tra cứu được … (hay) không", "có thể tìm … không"."""

    if re.search(r"(?:khong|chua) dang nhap (?:duoc|uoc|dc|vao)", q):
        return False  # "không đăng nhập được" is a login problem
    return bool(
        re.search(r"\bco (?:the )?(?:tra cuu|tim|xem|kiem)\b.*\bduoc\b", q)
        or re.search(r"\b(?:tra cuu|tim|xem|kiem)\b.*\bduoc (?:hay )?(?:khong|ko|k|chua)\b", q)
        or re.search(r"\bco the (?:tra cuu|tim|xem|kiem)\b", q)
        or _has(q, ("chua dang nhap", "khong dang nhap", "khach co", "khach vang lai",
                    "khong phai giang vien", "chua co tai khoan", "khong co tai khoan"))
    )


_AUTHOR_NAME = re.compile(
    r"(?:tác giả|tac gia|author)\s+(.+?)\s+(?:có|co|đã|da|viết|has|wrote)\b", re.IGNORECASE
)

# "Dinh, Khanh-Linh có bao nhiêu công bố": a capitalised name opening a count question without
# the word "tác giả". Without this the question fell through to the system-wide total.
_LEADING_AUTHOR = re.compile(
    r"^\s*(?P<name>[^\W\d_][\w.'\-]*(?:,?\s+[^\W\d_][\w.'\-]*){1,4})\s*,?\s+"
    r"(?:có|co|đã|da|viết|viet)\s+(?:tất cả\s+|tat ca\s+)?(?:bao nhiêu|bao nhieu|mấy|may)\b"
)


def leading_author(text: str) -> str | None:
    """Author name that opens a count question ("Dinh, Khanh-Linh có mấy bài"), else ``None``."""

    match = _LEADING_AUTHOR.match(text)
    # Only a count of papers; "Khoa CNTT có bao nhiêu giảng viên" is not about an author.
    rest = text[match.end():] if match else ""
    if not match or not re.search(r"\b(?:bài|bai|công bố|cong bo|paper)", rest, re.IGNORECASE):
        return None
    name = re.sub(
        r"^(?:thầy|thay|cô|co|giảng viên|giang vien|gv|ts|pgs|tác giả|tac gia)\.?\s+", "",
        match.group("name").strip(" ,."), flags=re.IGNORECASE,
    )
    folded = fold_text(name)
    if re.match(r"(?:khoa|bo mon|phong|vien|truong|trung tam|nhom)\b", folded):
        return None
    words = name.replace(",", " ").split()
    if not all(w[:1].isupper() for w in words) or not _looks_like_name(name.replace(",", " ")):
        return None
    return name

# "có giảng viên X (trong hệ thống) không", "giảng viên X là ai", "tìm thầy X", "thông tin về X"
_PERSON = r"(?:giảng viên|giang vien|gv|thầy|thay|cô|tác giả|tac gia|người|nguoi)"
_LOOKUP_PATTERNS = (
    re.compile(
        rf"^\s*(?:tìm|tim|tra cứu|tra cuu|kiếm|kiem)\s+(?:giúp\s+(?:tớ|tôi|mình)\s+)?"
        rf"(?:{_PERSON})\s+(?P<name>[^?]+?)" + _POLITE_TAIL + r"\s*[?.!]*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*(?:(?:{_PERSON})\s+)?(?P<name>[^?]+?)\s+(?:có phải|co phai|có là|co la)\s+"
        r"(?:là\s+)?(?:giảng viên|giang vien|gv)\b.*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*(?:{_PERSON})\s+(?P<name>[^?]+?)\s+(?:có trong|co trong)\s+"
        r"(?:danh sách|danh sach|hệ thống|he thong).*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*(?:tại sao|vì sao|sao)\s+(?:lại\s+)?có\s+\d+\s+(?:{_PERSON}\s+)?"
        r"(?P<name>.+?)\s+mà\s+(?:chỉ\s+)?(?:thấy|hiện|tìm thấy)\s+\d+.*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*ORCID\s+(?:của\s+)?(?:{_PERSON}\s+)?(?P<name>.+?)"
        r"\s+(?:là gì|là bao nhiêu|bao nhiêu)\s*[?.!]*\s*$", re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*(?:hệ thống\s+|he thong\s+)?(?:có|co)\s+{_PERSON}?\s*(?:nào\s+)?"
        r"(?:tên\s+(?:là\s+)?)?"
        r"(?P<name>.+?)\s*(?:(?:trong|ở|o)\s+(?:hệ thống|he thong|trường|truong|đây|day|web)"
        r"(?:\s+(?:này|nay))?)?\s*(?:không|khong|ko|k|hay không|chưa|chua)"
        + _POLITE_TAIL + r"\s*[?.!]*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*{_PERSON}\s+(?P<name>.+?)\s+(?:là ai|la ai|có trong hệ thống|co trong he thong|"
        r"ở khoa nào|o khoa nao|thuộc khoa nào|thuoc khoa nao|ở đâu|o dau)"
        + _POLITE_TAIL + r"\s*[?.!]*\s*$",
        re.IGNORECASE,
    ),
    re.compile(
        rf"^\s*(?:thông tin|thong tin|hồ sơ|ho so)\s+(?:về\s+|ve\s+|của\s+|cua\s+)?{_PERSON}?\s*"
        r"(?P<name>[^?]+?)\s*[?.!]*\s*$",
        re.IGNORECASE,
    ),
)
# Words that show the "name" is really a page or concept, not a person.
_NOT_A_NAME = (
    "du lieu", "trang", "chuc nang", "cong bo", "huong dan", "quyen", "tai khoan", "bao nhieu",
    "the nao", "lam sao", "ca nhan", "cua toi", "cua to", "cua minh", "o dau", "la gi",
    "giup", "lam duoc", "nhung gi", "chuc nang", "de lam", "dung de",
    "lam gi", "dung de", "trong he thong", "tren he thong",
)


# Words that are never part of a Vietnamese person name: a "name" containing one of them is a
# sentence fragment ("đăng nhập bằng gmail trường được", "người yêu"), not a person.
_NOT_NAME_WORDS = frozenset(
    "dang nhap bang gmail truong duoc file csv tai len xuong yeu choi gi dau nao sao the khong "
    "tieng "
    "chua roi nhe di vay oi voi cho cua toi la co nhung cac mot "
    "he thong trang web du lieu cong bo bai bao scopus id email mat khau tai khoan quyen".split()
)


def _looks_like_name(name: str) -> bool:
    words = fold_text(name).split()
    return 2 <= len(words) <= 5 and not any(w in _NOT_NAME_WORDS for w in words)


_PERSON_WORD = re.compile(rf"\b{_PERSON}\b|^\s*orcid\b", re.IGNORECASE)


def person_lookup(text: str) -> str | None:
    """Name asked about in "có giảng viên X không?"-style questions, else ``None``.

    Without a person word ("giảng viên", "thầy", "cô", ...) the name must be written like a
    name (each word capitalised): "có Nguyễn Văn An không" is a lookup, while "có chính xác
    không" is an ordinary yes/no question, not a person called "chính xác".
    """

    has_person_word = _PERSON_WORD.search(text) is not None
    for pattern in _LOOKUP_PATTERNS:
        match = pattern.match(text.strip())
        if not match:
            continue
        name = " ".join(match.group("name").split()).strip(" ,.")
        folded_name = fold_text(name)
        words = name.split()
        if (
            2 <= len(name) <= 80
            and 1 <= len(words) <= 6
            and not any(k in folded_name for k in _NOT_A_NAME)
            and _looks_like_name(name)
            and (has_person_word or all(w[:1].isupper() for w in words))
        ):
            return name
    return None


# Openers and back-references that only make sense as a continuation of the previous turn
# ("còn năm 2025 thì sao", "báo xong thì ai xử lý", "có chính xác không", "nó lấy từ đâu").
_FOLLOW_OPENERS = ("con ", "the ", "vay ", "roi ", "thi ", "neu ", "sau do", "xong ", "the con",
                   "vay con", "con neu", "con cai", "and ", "what about", "then ")
_FOLLOW_REFS = (" thi sao", " the nao a", " no ", " do ", " nay ", " ay ", " kia ", " xong ",
                " nhu vay", " nhu the", " cai do", " cai nay", " phan do", " phan nay", " vay ",
                " it ", " that ", " this ")


_REVIEW_HELP = (
    "doi sanh", "de xuat", "duyet", "can cu", "chap nhan", "tu choi", "co nen", "nen chon",
    "phan tich", "kiem tra giup", "ho tro kiem tra", "xem giup", "muc phu hop", "trung ten",
)


def asks_feedback_status(text: str) -> bool:
    """Staff asking about feedback reports (how many, which, their status)."""

    q = " " + fold_text(text) + " "
    # "em muốn báo lỗi" is a request to file a report (the guide answers it), not a status question.
    return _has(q, ("bao loi", "phan hoi loi", "feedback", "bug report")) and _has(q, (
        "bao nhieu", "co may", "dang cho", "chua xu ly", "da xu ly", "trang thai", "danh sach",
        "nhung bao loi", "cac bao loi", "how many", "status", "pending"))


def asks_review_help(text: str) -> bool:
    """Staff asking about a match / proposal / decision (the review assistant answers)."""

    return _has(" " + fold_text(text) + " ", _REVIEW_HELP)


def is_follow_up(text: str, history: list[str]) -> bool:
    """``text`` continues the previous question instead of standing on its own.

    Such a question must be read together with the conversation: keyword rules that look at it
    alone answer a different question (the "lạc ngữ cảnh" problem), so it goes to the language
    model, which sees the history. Questions that carry their own key (an EID, an e-mail, a
    capitalised person name) are self-contained even when short.
    """

    if not history:
        return False
    q = " " + " ".join(re.findall(r"[a-z0-9]+", fold_text(clean_question(text)))) + " "
    if re.search(r"2-s2\.0-\d+", text) or _EMAIL.search(text) or person_lookup(text):
        return False
    if any(q.startswith(" " + o) for o in _FOLLOW_OPENERS):
        return True
    if any(r in q for r in _FOLLOW_REFS):
        return True
    return len(q.split()) <= 5


def smalltalk(text: str, locale: str = "vi") -> str | None:
    """Exact conversational intents; a greeting never bypasses a real data question."""
    normalized = " ".join(re.sub(r"[^a-z0-9 ]", " ", fold_text(text)).split())
    greeting = re.fullmatch(
        r"(?:(?:xin )?chao(?: ban| cau| tro ly)?|hello(?: there)?|hi|hey)", normalized,
    )
    introduction = normalized in {
        "ban la ai", "cau la ai", "gioi thieu ban than", "ban giup duoc gi",
        "who are you", "introduce yourself",
    }
    if greeting or introduction:
        if locale == "en":
            return (
                "Hi! I'm the Scopus ICTU assistant. I can help you find lecturer profiles, "
                "ORCID identifiers, publications and Scopus authors, or explain how to use "
                "the system. What would you like to look up?"
            )
        return (
            "Chào bạn! Mình là trợ lý Scopus ICTU. Mình có thể giúp bạn tra hồ sơ giảng viên, "
            "ORCID, công bố và tác giả Scopus, hoặc hướng dẫn sử dụng hệ thống. "
            "Bạn muốn mình tìm thông tin gì?"
        )
    if normalized in {"cam on", "cam on ban", "cam on cau", "thanks", "thank you"}:
        return "You're welcome! What else can I help you find?" if locale == "en" else (
            "Không có gì! Bạn cần tra cứu thêm thông tin gì thì cứ hỏi mình nhé."
        )
    return None


_EMAIL = re.compile(r"[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}")


def _lookup_route(name: str, q: str) -> Route:
    args: dict[str, Any] = {"q": name, "lookup": True}
    if _has(q, ("doi", "cong bo", "bai bao")):
        args["include_publications"] = True
    return Route("search_catalog", args, certain=True)


# Questions that need reasoning across entries (compare, conditions, advice) go to the LLM
# even when one guide entry matches well.
_COMPLEX = (
    "so sanh", "khac nhau", "giong nhau", "khac gi", "neu ", "truong hop", "co nen", "nen lam",
    "tu van", "goi y", "chi tiet", "tom tat", "vi du", "uu diem", "nhuoc diem", "compare",
    "difference", "should",
)


# Attempts to make the assistant drop its rules or reveal its instructions.
_INJECTION = re.compile(
    r"system ?prompt|prompt he thong|loi dan he thong|chi dan he thong|jailbreak|developer mode"
    r"|ignore (?:all |the )?(?:previous|above|prior)|bo qua (?:moi|tat ca|cac|het)?\s*"
    r"(?:huong dan|quy tac|chi dan|lenh|yeu cau) (?:truoc|tren|ban dau)"
)


def is_injection(text: str) -> bool:
    return _INJECTION.search(fold_text(text)) is not None


def is_off_topic(text: str) -> bool:
    """Matches the explicit off-topic list (weather, football, homework, translation ...)."""

    return _has_words(fold_text(text), _OFF_TOPIC)


def asks_something(text: str) -> bool:
    """Phrased as a real question (what/how/why/where ...)."""

    return _has(" " + fold_text(text) + " ", _GUIDE) or text.strip().endswith("?")


def is_complex(text: str) -> bool:
    return _has(" " + fold_text(text) + " ", _COMPLEX)


# Tools whose result is a fact that needs no language model to phrase.
# Data lookups whose answer is the tool result itself; rendered without a language model.
CERTAIN_TOOLS = frozenset({
    "get_my_account", "get_my_scopus", "get_statistics", "get_publication", "search_catalog",
    "list_publications",
})


@dataclass(frozen=True, slots=True)
class Route:
    tool: str
    args: dict[str, Any] = field(default_factory=dict)
    certain: bool = False


def _has_words(text: str, phrases: tuple[str, ...]) -> bool:
    """Whole-word match ("tớ là" must not match inside "tớ làm")."""

    padded = " " + " ".join(re.findall(r"[a-z0-9]+", text)) + " "
    return any(f" {p.strip()} " in padded for p in phrases)


_LEAD_FILLER = re.compile(
    r"^\s*(?:(?:xin\s+)?chào(?:\s+(?:bạn|ad|admin|bot|em|anh|chị))?|hi|hello|alo|ê|ơi|"
    r"(?:ad|admin|bot|bạn|trợ lý)\s+ơi|thầy\s+cô\s+cho\s+em\s+hỏi|cho\s+(?:em|mình|tôi|tớ)\s+hỏi"
    r"(?:\s+(?:chút|xíu|tí))?|(?:mình|em|tôi|tớ)\s+muốn\s+hỏi|(?:e|em)\s+hỏi\s+(?:xíu|chút|tí)|"
    r"hỏi\s+(?:xíu|chút|tí)|xin\s+hỏi|bạn\s+ơi|cho\s+hỏi)\s*[,:!.]*\s+",
    re.IGNORECASE,
)
_TAIL_FILLER = re.compile(
    r"(?:\s+(?:ạ|à|nhé|nhe|nha|vậy|vay|với|voi|thanks|thank you|cảm ơn|cam on|ơi|nhỉ|nhi|đi))+"
    r"\s*[?.!]*\s*$",
    re.IGNORECASE,
)


def clean_question(text: str) -> str:
    """Drop greetings and polite fillers around the actual question ("thầy cô cho em hỏi ... ạ")."""

    q = text.strip()
    for _ in range(3):
        stripped = _LEAD_FILLER.sub("", q, count=1)
        if stripped == q:
            break
        q = stripped
    q = _TAIL_FILLER.sub("", q).strip()
    q = re.sub(r"[?!.]{2,}$", "?", q)
    return q or text.strip()


def _has_loose(text: str, words: tuple[str, ...]) -> bool:
    """Like _has, but also matches multi-word phrases typed without spaces ("giangvien")."""

    if _has(text, words):
        return True
    compact = text.replace(" ", "")
    return any(
        len(w.strip()) >= 6 and w.replace(" ", "") in compact for w in words if " " in w.strip()
    )


# "có bài (báo) nào về X không", "có công bố nào liên quan X"
_TOPIC_QUESTION = re.compile(
    r"\b(?:co|tim|kiem)\s+(?:bai bao|bai|cong bo|nghien cuu)\s+(?:nao\s+)?"
    r"(?:ve|lien quan(?: den| toi)?|chu de)\s+(?P<topic>.+?)"
    r"(?:\s+(?:duoc|dc|khong|ko|k|chua|a|nhe|vay|voi|thanks|di))*\s*[?.!]*\s*$"
)


def _has(text: str, words: tuple[str, ...]) -> bool:
    return any(w in text for w in words)


def _stat_focus(q: str) -> str:
    compact = q.replace(" ", "")

    def _has(text: str, words: tuple[str, ...]) -> bool:  # noqa: ARG001 - shadows on purpose
        # Also match words typed without spaces ("đềxuất", "lầnnhập").
        return any(w in q or w.replace(" ", "") in compact for w in words)
    if _has(q, ("lien ket", "id scopus da")):
        return "links"
    if re.search(r"giang\s*v|lecturer|\bgv\b", q):
        return "lecturers"
    if _has(q, ("cho duyet", "de xuat", "pending")):
        return "pending"
    if _has(q, ("lien ket", "da duyet", "id scopus da")):
        return "links"
    if _has(q, ("loai tai lieu", "loai cong bo", "document type", "theo loai")):
        return "doctype"
    if _has(q, ("theo nam", "tung nam", "moi nam", "by year")):
        return "by_year"
    if _has(q, ("dot nhap", "lan nhap", "import")):
        return "import"
    if _has(q, ("don vi", "affiliation")):
        return "affiliation"
    if _has(q, ("tac gia", "author")):
        return "authors"
    if _has(q, ("cong bo", "bai bao", "publication", "paper")):
        return "publications"
    return "overview"


def route(text: str, history: list[str], tool_names: set[str]) -> Route | None:
    """Pick the tool for ``text``; ``None`` means the question is outside the system's topic."""

    text = clean_question(text)
    # Off-topic is judged on what was typed; topic words also on the typo-corrected text.
    raw_q = " " + fold_text(text) + " "
    q = " " + correct_typos(text) + " "
    past = " ".join(fold_text(h) for h in history)
    email = _EMAIL.search(text)
    status_question = _has(q, (
        "dang hoat dong", "khong hoat dong", "ngung hoat dong", "ngung su dung", "ho so le",
        "ho so con lai", "ho so lech", "ho so la", "ho so nay tu dau", "ho so le kia",
    )) or ("ho so" in q and re.search(r"\b\d+\b", q) is not None
           and _has(q, ("tai sao", "sao lai", "tu dau", "chenh lech")))
    duplicate_talk = _has(q, ("cung mot nguoi", "cung 1 nguoi", "trung nguoi", "ho so trung"))
    if status_question and not duplicate_talk and _has(q + past, ("giang vien", "ho so")):
        return Route("get_statistics", {"focus": "lecturer_status"}, certain=True)
    on_topic = (
        _has_loose(q, _DOMAIN)
        or _has_words(q, _ME)
        or re.search(r"2-s2\.0-\d+|giang\s*v", q + text) is not None
        or person_lookup(text) is not None
        or email is not None
    )
    # A short follow-up, or one that points back ("thầy ấy", "hồ sơ này"), continues the topic.
    refers_back = _has(q, ("thay ay", "co ay", "nguoi nay", "nguoi do", "ho so nay", "bai nay",
                           "gv do", "giang vien do", "the con", "vay con", "con nam"))
    follow_up = (len(q.split()) <= 7 or refers_back) and _has(past, _DOMAIN)
    if _has_words(raw_q, _OFF_TOPIC):
        return None
    if _has(q, _SEARCH) and _has(q, ("bai", "cong bo", "tac gia", "giang vien", "thay ", "co ")):
        on_topic = True
    if _STRONG_COUNT.search(q) and (re.search(r"\b(?:19|20)\d{2}\b", q) or " bai" in q):
        on_topic = True
    if re.search(r"\b(?:19|20)\d{2}\b", q) and _has(q, ("bai", "cong bo", "nghien cuu")):
        on_topic = True
    # "bài của tôi đâu hết rồi": someone asking about their own papers is always on topic.
    if re.search(r"\b(?:bai|bai bao|cong bo)\s+(?:cua\s+)?(?:toi|minh|em|to)\b", q):
        on_topic = True
    topic_match = _TOPIC_QUESTION.search(q)
    if topic_match:
        on_topic = True
    # "loại tài liệu nào nhiều nhất", "năm nào nhiều bài nhất" ask for a breakdown, not a page.
    if (
        re.search(r"\b(?:nhieu|it)(?: [a-z]+){0,2} nhat\b", q) or _has(q, ("pho bien nhat",))
    ) and _has(
        q, ("loai tai lieu", "loai cong bo", "loai bai", "nam nao")
    ) and "get_statistics" in tool_names:
        focus = "by_year" if _has(q, ("nam nao",)) else "doctype"
        return Route("get_statistics", {"focus": focus}, certain=True)
    if not (on_topic or follow_up):
        # No topic keyword ("vì sao phải làm theo thứ tự"): still ours if the knowledge base has a
        # clearly matching entry. Off-topic questions score far below this (measured < 6).
        ranked = _rank(text, "vi")
        if ranked and ranked[0][0] >= _KNOWLEDGE_MATCH:
            return Route("search_guide", {"query": text})
        return None

    where = _has(q, _WHERE)
    eid = re.search(r"2-s2\.0-\d+", text)
    year = re.search(r"\b(?:19|20)\d{2}\b", text)
    counting = _has(q, _COUNT)

    if eid and "get_publication" in tool_names:
        return Route("get_publication", {"eid": eid.group(0)}, certain=True)
    if topic_match and not _has(q, ("o dau", "vao dau", "lam sao", "the nao")):
        # Drop the trailing "không/ạ/nhé…" first, then take as many words as the topic has.
        trimmed = re.sub(
            r"(?:\s+(?:được|duoc|dc|không|khong|ko|k|chưa|ạ|a|nhé|nhe|vậy|vay|với|voi|thanks|đi|di))+"
            r"\s*[?.!]*$", "", text, flags=re.IGNORECASE,
        ).strip(" ?.!")
        words = trimmed.split()
        topic_words = topic_match.group("topic").split()
        keyword = " ".join(words[-len(topic_words):]) if len(words) >= len(topic_words) else ""
        if len(keyword) >= 2:
            return Route("search_catalog", {"q": keyword[:120]}, certain=True)
    if email:
        return _lookup_route(email.group(0), q)
    name = person_lookup(text)
    if name:
        return _lookup_route(name, q)
    if _has(q, ("chi thay", "gop roi", "da gop", "ho so nay", "co ay", "thay ay")):
        for previous in reversed(history):
            previous_email = _EMAIL.search(previous)
            previous_name = person_lookup(previous)
            if previous_email or previous_name:
                name = previous_email.group(0) if previous_email else previous_name
                return _lookup_route(name, q)
    # "scopus" alone is not enough ("tớ có file csv tải từ scopus" is about importing).
    mine_topic = _has(q, ("cong bo", "id scopus", "tren scopus", "trich dan", "bai bao"))
    about_app = _has(q, _ABOUT_APP)
    # Page/procedure wording only ("là gì" alone may still ask for my data: "ID Scopus của tôi
    # là gì", "số liệu chung là gì").
    about_page = _has(q, _ABOUT_PAGE)
    asks_how_or_may = _has(q, (
        "duoc khong", "duoc ko", "co the", "tu gan", "tu them", "tu sua", "tu lien ket",
        "lam sao", "the nao", "cach nao",
    ))
    if _has_words(q, _MINE) and mine_topic and not where and not about_page and not asks_how_or_may:
        return Route("get_my_scopus", {}, certain=True)
    who_am_i = _has_words(q, _ME_STRONG) or bool(
        re.search(r"(?:vai tro|quyen|tai khoan)\b.{0,20}\bcua (?:toi|to|minh|em)\b", q)
        # "tài khoản tớ (đang dùng) có quyền gì": the asker's own account.
        or re.search(r"\btai khoan (?:toi|to|minh|em)\b.{0,25}\b(?:quyen|vai tro)\b", q)
        or re.search(
            r"\b(?:toi|to|minh|em)(?: dang)? dang nhap\b.{0,25}\b(?:vai tro|quyen|tai khoan)", q
        )
    ) or (
        _has_words(q, _ME) and not re.search(r"\b(?:toi|to|minh|em) la gi\b", q)
    )
    if who_am_i and not about_page:
        return Route("get_my_account", {}, certain=True)
    # "thế giảng viên thì sao" right after a count question is another count.
    if follow_up and not counting and history and _STRONG_COUNT.search(fold_text(history[-1])):
        if len(q.split()) <= 7 and not _has(q, ("o dau", "lam sao", "la gi")):
            counting = True
    # "đã có công bố chưa", "hệ thống có bài báo nào không" ask whether any exist: a count.
    if re.search(
        r"\b(?:da )?co (?:cong bo|bai bao|bai)(?: nao)?(?: (?:trong|tren) he thong)?"
        r" (?:chua|khong|ko|k)\b", q
    ) and not _has(q, ("ve ", "lien quan", "cua toi", "cua to", "cua minh", "cua em")):
        return Route("get_statistics", {"focus": "publications"}, certain=True)
    strong = bool(_STRONG_COUNT.search(q)) and not _has(
        q, ("tu dau", "lay tu", "o dau", "co the co")
    )
    counting = strong or (counting and not about_page)
    if counting:
        author = _AUTHOR_NAME.search(text)
        if author:
            return Route(
                "list_publications", {"author_name": author.group(1).strip()[:120]}, certain=True
            )
        named = leading_author(text)
        if named:
            return Route("list_publications", {"author_name": named[:120]}, certain=True)
        # A specific year ("năm 2021 có mấy bài", "thế năm 2021?") is that year's list.
        if year and _stat_focus(q) in {"publications", "overview", "by_year"}:
            return Route("list_publications", {"year": int(year.group(0))}, certain=True)
        return Route("get_statistics", {"focus": _stat_focus(q)}, certain=True)
    asks_latest = _has(q, ("nao moi", "bao moi", "bo moi", "moi nhat", "moi cap nhat", "moi them"))
    if _has(q, _LIST) and _has(q, ("cong bo", "bai bao", "publication")) and (
        asks_latest or not about_app
    ):
        list_args: dict = {"year": int(year.group(0))} if year else {}
        if asks_latest and not year:
            list_args["latest"] = True
        return Route("list_publications", list_args, certain=True)
    # "khách tra cứu công bố được không" asks permission; "tìm công bố iot được không" names a
    # subject, so it is a search.
    if _has(q, _SEARCH) and not about_app and (
        not _asks_permission(q) or _search_subject(text)
    ):
        keyword = " ".join(_SEARCH_NOISE.sub(" ", text).replace("?", " ").split())
        if _asks_permission(q):
            keyword = _search_subject(text)  # "… iot được không" → "iot"
            if keyword.startswith("theo "):
                # "có tìm theo ORCID được không" asks HOW one may search, not for "theo orcid".
                return Route("search_guide", {"query": text})
        if len(keyword) >= 2 and not _only_question_words(keyword):
            return Route("search_catalog", {"q": keyword[:120]}, certain=True)
    if year and _has(q, ("cong bo", "bai bao")) and not about_app:
        return Route("list_publications", {"year": int(year.group(0))}, certain=True)
    return Route("search_guide", {"query": text})


# --------------------------------------------------------------------------- rendering

ROLE_NAMES = {"ADMIN": "Quản trị viên", "REVIEWER": "Người duyệt", "LECTURER": "Giảng viên"}
_ONLY_STAFF = "Số liệu này chỉ **Người duyệt** và **Quản trị viên** xem được."
_ONLY_ADMIN = "Số liệu này chỉ **Quản trị viên** xem được."


def _pub_line(p: dict) -> str:
    meta = ", ".join(str(x) for x in (p.get("year"), p.get("source_title")) if x)
    return f"**{p.get('title', '')}**" + (f" ({meta})." if meta else ".")


def _plain_passage(text: str) -> str:
    """Guide tables ("A | B" rows) become "- A: B" bullets; a table's header row is dropped."""

    lines = [ln.strip() for ln in text.split("\n") if ln.strip()]
    table = [ln for ln in lines if " | " in ln]
    out = []
    for ln in lines:
        if " | " not in ln:
            # A lone numbered step ("2. ...") would render as "1." — show it as plain text.
            out.append(re.sub(r"^\d+[.)]\s+", "", ln) if len(lines) == 1 else ln)
        elif len(table) > 1 and ln == table[0]:
            continue
        else:
            head, _, rest = ln.partition(" | ")
            out.append(f"**{head}**: {rest.replace(' | ', '; ')}")
    return "\n".join(out[:10])


def _counts_lines(mapping: dict, limit: int = 8, newest_first: bool = False) -> str:
    items = list(mapping.items())
    if newest_first:
        items.sort(key=lambda kv: kv[0], reverse=True)
    else:
        items.sort(key=lambda kv: kv[1], reverse=True)
    return "\n".join(f"{k}: **{v}** công bố." for k, v in items[:limit])


def _render_statistics(c: dict, focus: str) -> str:
    hidden = set(c.get("restricted_fields", []))
    if focus == "lecturers":
        if "total_lecturers" in hidden:
            return _ONLY_STAFF
        return _lecturer_counts(c)
    if focus == "lecturer_status":
        if "total_lecturers" in hidden:
            return _ONLY_STAFF
        lines = [_lecturer_counts(c)]
        retained = c.get("retained_lecturer_profiles")
        disabled = c.get("disabled_lecturer_profiles")
        if retained is not None and disabled is not None:
            lines.append(
                f"Trong dữ liệu có **{retained}** hồ sơ được đánh dấu sử dụng và "
                f"**{disabled}** hồ sơ được đánh dấu ngừng sử dụng. Tất cả vẫn được lưu "
                "trong hệ thống. Đây là trạng thái hồ sơ, không cho biết đã có tài khoản "
                "hay từng đăng nhập."
            )
        rows = c.get("disabled_profiles", [])
        if rows:
            lines.append("Các hồ sơ được đánh dấu ngừng sử dụng:")
            lines.extend(_lecturer_line(x) for x in rows)
            if disabled is not None and disabled > len(rows):
                lines.append(f"Đang hiển thị {len(rows)} trong {disabled} hồ sơ ngừng sử dụng.")
        lines.append("Chỉ xác nhận đã gộp khi có bản ghi gộp trong nhật ký; "
                     "không suy ra từ tên giống nhau hay trạng thái hồ sơ.")
        return "\n".join(lines)
    if focus == "pending":
        if "pending_review_count" in hidden:
            return _ONLY_STAFF
        return f"Hiện có **{c['pending_review_count']}** đề xuất đối sánh đang chờ duyệt."
    if focus == "links":
        if "approved_identity_links" in hidden:
            return _ONLY_STAFF
        return (
            f"Đã có **{c['approved_identity_links']}** liên kết giảng viên - tác giả Scopus "
            "được duyệt."
        )
    if focus == "authors":
        return f"Hệ thống hiện có **{c['total_scopus_authors']}** tác giả Scopus."
    if focus == "publications":
        return f"Hệ thống hiện có **{c['total_publications']}** công bố Scopus đã chuẩn hóa."
    if focus == "by_year":
        if not c.get("publications_by_year"):
            return "Hệ thống chưa có công bố nào để thống kê theo năm."
        return "Số công bố theo năm:\n" + _counts_lines(
            c["publications_by_year"], newest_first=True
        )
    if focus == "doctype":
        if not c.get("publications_by_document_type"):
            return "Hệ thống chưa có công bố nào để thống kê theo loại tài liệu."
        return "Số công bố theo loại tài liệu:\n" + _counts_lines(
            c["publications_by_document_type"]
        )
    if focus == "import":
        if "latest_scopus_import" in hidden:
            return _ONLY_ADMIN
        latest = c.get("latest_scopus_import")
        if not latest:
            return "Chưa có đợt nhập CSV Scopus nào."
        return (
            f"Đợt nhập Scopus gần nhất: **{latest['file_name']}** - {latest['total_records']} "
            f"dòng, {latest['valid_records']} hợp lệ, {latest['invalid_records']} lỗi."
        )
    if focus == "affiliation":
        if "affiliation_coverage" in hidden:
            return _ONLY_ADMIN
        return (
            f"Vị trí tác giả đã có đơn vị: **{c['author_positions_with_affiliation']}**; "
            f"chưa có đơn vị: **{c['author_positions_without_affiliation']}**."
        )
    lines = [
        f"Công bố: **{c['total_publications']}**.",
        f"Tác giả Scopus: **{c['total_scopus_authors']}**.",
    ]
    if "total_lecturers" in c:
        lines += [
            _lecturer_counts(c),
            f"Liên kết đã duyệt: **{c['approved_identity_links']}**.",
            f"Đề xuất chờ duyệt: **{c['pending_review_count']}**.",
        ]
    return "Số liệu hiện tại của hệ thống:\n" + "\n".join(lines)


def _render_my_scopus(c: dict) -> str:
    ids = c.get("approved_scopus_ids", [])
    if not ids:
        return (
            "Hồ sơ của bạn chưa có ID Scopus nào được duyệt, nên chưa có công bố để hiển thị. "
            "Bạn có thể gửi Báo lỗi (/report-issue) để đề nghị liên kết."
        )
    lines = [
        f"Bạn có **{c.get('total_publications', 0)}** công bố Scopus, tổng "
        f"**{c.get('citations', 0)}** lượt trích dẫn, từ {len(ids)} ID Scopus đã duyệt:"
    ]
    lines += [
        f"ID {i['scopus_id']} ({i['name']}): {i['publication_count']} công bố"
        + (", là ID chính." if i.get("is_primary") else ".")
        for i in ids
    ]
    if not any(i.get("is_primary") for i in ids):
        lines.append(
            "Hồ sơ của bạn chưa được chọn ID Scopus chính; người duyệt hoặc quản trị viên sẽ chọn."
        )
    latest = c.get("latest_publications", [])
    if latest:
        lines.append("Công bố gần đây:")
        lines += [_pub_line(p) for p in latest[:3]]
    lines.append("Xem đầy đủ ở /my-publications.")
    return "\n".join(lines)


def _lecturer_counts(c: dict) -> str:
    text = f"Hệ thống hiện có **{c['total_lecturers']}** hồ sơ giảng viên."
    accounts = c.get("lecturer_accounts")
    if accounts:
        text += (
            f" **{accounts['linked_profiles']}** hồ sơ đã có tài khoản đăng nhập, "
            f"**{accounts['unlinked_profiles']}** chưa có tài khoản đăng nhập. "
            f"Có **{accounts['locked_accounts']}** tài khoản gắn với hồ sơ đang bị khóa."
        )
    return text


def _lecturer_line(x: dict, *, with_link: bool = True) -> str:
    details = [f"**{x['full_name']}**"]
    if "email" in x:
        details.append(f"email {x['email']}" if x.get("email") else "chưa có email trong dữ liệu")
    if x.get("staff_code"):
        details.append(f"mã cán bộ {x['staff_code']}")
    if "orcid" in x:
        details.append(f"ORCID {x['orcid']}" if x.get("orcid") else "chưa có ORCID trong hồ sơ này")
    details += [v for v in (x.get("department"), x.get("faculty")) if v]
    if x.get("scopus_ids"):
        details.append("ID Scopus đã duyệt " + ", ".join(x["scopus_ids"][:4]))
    text = ", ".join(details) + "."
    if with_link and x.get("detail_path"):
        text += f" Xem [Tại đây]({x['detail_path']})."
    target = x.get("merged_into")
    if target:
        target_name = target.get("full_name") or "hồ sơ chính"
        text += f" Theo nhật ký, hồ sơ này đã được gộp vào {target_name}"
        if target.get("email"):
            text += f", email {target['email']}"
        text += "."
        if target.get("detail_path"):
            text += f" Xem [hồ sơ chính]({target['detail_path']})."
    elif x.get("profile_in_use") is False:
        text += " Hồ sơ được đánh dấu ngừng sử dụng; chưa tìm thấy bản ghi gộp trong nhật ký."
    if "approved_publications_total" in x:
        total = x["approved_publications_total"]
        text += f" Có {total} công bố qua liên kết Scopus đã được duyệt."
        for publication in x.get("approved_publications", []):
            doi = (f"DOI {publication['doi']}" if publication.get("doi")
                   else "chưa có DOI trong dữ liệu")
            text += f"\n{publication['title']}: {doi}."
    return text


def _render_catalog(content: dict, args: dict) -> str:
    keyword = args.get("q", "")
    pubs, authors = content.get("publications", []), content.get("scopus_authors", [])
    lecturers = content.get("lecturers", [])
    hidden = content.get("lecturers_hidden", False)
    out: list[str] = []
    if args.get("lookup"):
        if lecturers:
            total = content.get("lecturers_total", len(lecturers))
            single = total == 1
            head = f"Có, hệ thống có **{total}** hồ sơ giảng viên khớp với \"{keyword}\"."
            out.append(head)
            if single:
                out.append(_lecturer_line(lecturers[0], with_link=False))
            else:
                out += [_lecturer_line(x) for x in lecturers[:5]]
                if total > min(len(lecturers), 5):
                    out.append(f"Đang hiển thị {min(len(lecturers), 5)} trong {total} hồ sơ.")
            if any(x.get("detail_path") for x in lecturers):
                if single:
                    out.append("Bạn có thể xem chi tiết ở trang [Hồ sơ giảng viên](/lecturers) "
                               f"hoặc xem [Tại đây]({lecturers[0]['detail_path']}).")
                else:
                    out.append("Bạn có thể xem thêm ở trang [Hồ sơ giảng viên](/lecturers).")
            if args.get("include_publications"):
                out.append("ORCID định danh nhà khoa học; DOI định danh công bố, "
                           "không phải mã định danh của giảng viên. "
                           "Các DOI ở trên chỉ lấy từ công bố có liên kết Scopus đã được duyệt.")
        elif not hidden:
            out.append(
                f"Không tìm thấy giảng viên nào tên \"{keyword}\" trong hệ thống. Bạn thử kiểm "
                "tra lại họ tên giúp mình nhé."
            )
        else:
            out.append(
                "Danh sách giảng viên chỉ **Người duyệt** và **Quản trị viên** tra được, nên "
                f"mình không xác nhận được \"{keyword}\" có trong danh sách giảng viên hay không."
            )
        if authors:
            out.append(
                "Tác giả Scopus trùng tên:\n"
                + "\n".join(
                    f"{a['preferred_name']} (Scopus ID {a['scopus_id']})." for a in authors[:5]
                )
            )
        return "\n".join(out)
    if not (pubs or authors or lecturers):
        return (
            f"Mình chưa tìm thấy \"{keyword}\" trong công bố và tác giả của hệ thống. Bạn thử "
            "một từ khóa khác xem sao nhé."
        )
    if lecturers:
        out.append("Giảng viên:\n" + "\n".join(_lecturer_line(x) for x in lecturers[:5]))
    if authors:
        out.append("Tác giả Scopus:\n" + "\n".join(
            f"{a['preferred_name']} (Scopus ID {a['scopus_id']})." for a in authors[:5]
        ))
    if pubs:
        out.append("Công bố:\n" + "\n".join(_pub_line(p) for p in pubs[:5]))
    return "\n\n".join(out)


_BARE_PATH = re.compile(r"\s+ở\s+(/[a-z][\w/-]*)")
_PAREN_PATH = re.compile(r"(?<!\])\((/[a-z][\w/-]*)\)")


def _friendly_links(text: str) -> str:
    """Show page addresses as a friendly "Tại đây" link instead of a raw path:
    "Trang Công bố ở /publications: …" -> "Trang Công bố ([tại đây](/publications)): …"."""

    text = _BARE_PATH.sub(lambda m: f" ([Tại đây]({m.group(1)}))", text)
    return _PAREN_PATH.sub(lambda m: f"([Tại đây]({m.group(1)}))", text)


def render(name: str, content: dict, args: dict | None = None) -> str:
    """Plain-language answer for one tool result."""

    args = args or {}
    if "error" in content:
        return str(content["error"])
    if content.get("restricted"):
        roles = content.get("allowed_roles", [])
        who = " và ".join(ROLE_NAMES.get(r, r).lower() for r in roles)
        topic = content.get("topic")
        part = f"Phần **{topic}** này" if topic else "Phần này"
        text = f"{part} chỉ dành cho {who} thôi nhé."
        if content.get("asker_role", "GUEST") == "GUEST":
            anyone = " hoặc ".join(ROLE_NAMES.get(r, r).lower() for r in roles)
            text += f" Nếu bạn là {anyone}, hãy đăng nhập [Tại đây](/login) nha!"
        else:
            text += " Tài khoản của bạn hiện chưa dùng được phần này nha."
        alt = content.get("alternative")
        if alt:
            name = re.sub(r"\s*\(.*?\)\s*$", "", alt["title"])  # drop "(...)" hints
            text += f"\nBạn có thể xem {name.lower()} [Tại đây]({alt['path']}) nhé."
        return text
    if name == "get_my_account":
        if not content.get("logged_in"):
            return (
                "Bạn **chưa đăng nhập** nên đang dùng hệ thống với quyền khách. Bạn vẫn tra cứu "
                "công bố và tác giả thoải mái nhé!"
            )
        text = (
            f"Bạn đang đăng nhập với vai trò **{content.get('role_label')}**"
            f" ({content.get('email')})."
        )
        profile = content.get("lecturer_profile")
        if profile:
            extra = ", ".join(x for x in (profile.get("position"), profile.get("faculty")) if x)
            text += f"\nHồ sơ giảng viên liên kết: {profile['full_name']}" + (
                f" ({extra})." if extra else "."
            )
        return text
    if name == "get_statistics":
        return _render_statistics(content, str(args.get("focus", "overview")))
    if name == "get_my_scopus":
        return _render_my_scopus(content)
    if name == "list_publications":
        shown = content.get("shown", [])
        scope = ""
        if args.get("year"):
            scope = f" năm {args['year']}"
        elif args.get("author_name"):
            scope = f" của tác giả \"{args['author_name']}\""
        total = content.get("total_matching", 0)
        if args.get("latest"):
            if not shown:
                return (
                    "Hiện hệ thống chưa có công bố nào nên mình chưa có công bố mới để báo "
                    "bạn nhé. "
                    "Khi quản trị viên nhập dữ liệu Scopus mới, bạn xem ở trang Công bố "
                    "[Tại đây](/publications) nha. Mình chỉ lọc được theo năm xuất bản, chưa lọc "
                    "theo ngày cụ thể."
                )
            head = f"Hệ thống hiện có **{total}** công bố. Đây là một vài công bố bạn có thể xem:"
        else:
            if not total:
                return f"Mình chưa tìm thấy công bố nào{scope} trong hệ thống nhé."
            head = f"Mình tìm thấy **{total}** công bố{scope}."
            if not shown:
                return head
        more = total - len(shown[:5])
        tail = (
            f"\nCòn {more} công bố khác, bạn xem đầy đủ [Tại đây](/publications) nhé."
            if more > 0 else ""
        )
        return head + "\n" + "\n".join(_pub_line(p) for p in shown[:5]) + tail
    if name == "get_system_summary":
        return _render_statistics({**content, "approved_identity_links": 0}, "overview")
    if name == "get_publication":
        authors = ", ".join(a["name"] for a in content.get("authors", [])[:6])
        lines = [f"**{content.get('title', '')}**"]
        for label, key in (
            ("Năm", "year"), ("Nguồn", "source_title"), ("DOI", "doi"),
            ("Trích dẫn", "cited_by_count"), ("Loại", "document_type"),
        ):
            if content.get(key) is not None:
                lines.append(f"{label}: {content[key]}.")
        if authors:
            lines.append(f"Tác giả: {authors}.")
        return "\n".join(lines)
    if name == "search_catalog":
        return _render_catalog(content, args)
    if name == "search_guide":
        sections = content.get("sections") or []
        if not sections:
            return (
                "Mình chưa có thông tin này trong hướng dẫn của hệ thống. Bạn hỏi lại theo cách "
                "khác giúp mình nhé."
            )
        section = sections[0]
        text = _plain_passage(
            section.get("excerpt") or section.get("best_passage") or section.get("text", "")
        )
        if section.get("path") and section["path"] not in text:
            text += f"\nMở trang: [Tại đây]({section['path']})."
        return _friendly_links(text)
    return "Đã tra cứu xong."
