"""Deterministic lexical ranking over registry metadata."""
from collections import Counter
from math import log
import re
import unicodedata

_BASE_STOP = frozenset(
    "a an and are as at be by do for from how i in is it of on or the to use when with "
    "me my can want help need tôi bạn cho cần với và các một để nhưng".split()
)
STOP = _BASE_STOP | frozenset(
    "what which who where why into onto about just say hello hi thanks thank please "
    "one two three plus minus yes no not dont does did have has had "
    "this that these those there here".split()
)
_NEGATION_HEAD_RE = re.compile(
    r"(?i)(?:\b(?:no\s+need\s+(?:for|to)|do\s+not|don['’]?t|without|skip|avoid|never)\b|\bkhông\s+(?:dùng|cần)\b)"
)
_NEGATION_PARENTHETICAL_RE = re.compile(
    r"(?i)\b(no\s+need\s+(?:for|to)|do\s+not|don['’]?t|without|skip|avoid|never)\s*,\s*[^,.;:!?\n]{1,40},\s*"
)
_NEGATION_SPAN_RE = re.compile(
    r"(?i)(?:\b(?:no\s+need\s+(?:for|to)|do\s+not|don['’]?t|without|skip|avoid|never)\b|\bkhông\s+(?:dùng|cần)\b)"
    r"(?:[,\s]+please\b)?"
    r"(?:(?!(?:\b(?:but|however|instead|please|nhưng)\b|"
    r",\s*(?:only|then|instead|still|just|also|check|verify|validate|test|run|build|create|write|read|edit|update|"
    r"design|route|find|search|load|inspect|analyze|audit|review|summarize|summarise|translate|convert|export|import|"
    r"sync|deploy|package|release|debug|fix|implement|generate|extract|parse|format|refactor|optimize|scan|list|show|"
    r"compare|merge|archive|record|use|keep|preserve|harden|dịch|tóm|kiểm|tạo|viết|đọc|sửa|chạy|tìm|quét|xuất|nhập|đồng|"
    r"gộp|lưu|giữ|phân|đánh|soát|thiết|triển)\b|"
    r",\s*(?:(?!(?:[^,.;:!?\n]*(?:,\s*)?\b(?:and|or|nor|và|hay|hoặc)\b))|"
    r"(?=[^,.;:!?\n]*\b(?:is|are|was|were|be|has|have|had|do|does|did|can|could|should|must|will|would|may|might|"
    r"pass|passes|passed|build|builds|built|run|runs|work|works|keep|keeps|stay|stays|succeed|succeeds|remain|remains|"
    r"use|uses|need|needs|support|supports|require|requires|allow|allows|make|makes|enforce|enforces)\b))|"
    r"[.;:!?\n])).)*"
)
_PRESERVE_TRAILING_S = frozenset({
    "this", "thus", "plus", "less", "pass", "mass", "loss", "boss",
    "does", "goes", "was", "has", "yes", "ios", "aws", "gcs", "rds",
    "k8s", "lfs", "tls", "dns", "cors", "saas", "bias", "canvas", "alias", "atlas",
    "series", "species", "news",
})
_ACRONYM_PLURALS = {
    "apis": "api",
    "urls": "url",
    "uris": "uri",
    "clis": "cli",
    "sdks": "sdk",
}
_IE_PLURALS = frozenset({"cookies", "movies", "proxies", "brownies", "binaries"}) - {"proxies", "binaries"}
_ES_ENDINGS = ("ches", "shes", "xes", "ses", "zes")
_DEDUPE_CONSONANTS = frozenset("bdgmnprt")
_SILENT_E_ROOTS = frozenset({
    "us", "reus", "sav", "cod", "typ", "fil", "lin", "rul", "gat", "stat", "scop", "nam",
    "writ", "mak", "tak", "giv", "mov", "shar", "stor", "restor", "explor", "ignor",
    "compar", "prepar", "declar", "past", "pars", "clos", "choos", "caus", "paus", "brows",
    "leas", "releas", "increas", "decreas", "eras", "phas", "merg", "chang", "manag",
    "arrang", "exchang", "stag", "pag", "guid", "hid", "slid", "scal", "stal", "compil",
    "profil", "schedul", "delet", "complet", "not", "quot", "sync",
}) - {"sync"}
_SILENT_E_SUFFIXES = (
    "at", "ut", "iz", "yz", "os", "ur", "ir", "ud", "id", "dg", "rg",
    "uc", "ac", "nc", "rc", "lv", "rv", "ov", "ev", "av", "iv", "uv",
    "bl", "dl", "gl", "pl", "tl", "zl",
)
_SILENT_E_EXCEPTIONS = frozenset({
    "sync", "limit", "audit", "edit", "visit", "wait", "suit", "quit", "split", "commit",
    "submit", "emit", "omit", "permit", "format", "combat", "repeat", "treat", "beat",
    "seat", "heat", "chat", "flat", "float", "coat", "boat", "shout", "scout", "about",
    "build", "guild", "avoid", "void", "liquid", "solid", "valid", "rapid", "rigid",
    "fluid", "occur", "blur", "slur", "spur", "pour", "tour", "sour", "flour", "scour",
    "devour", "arc", "panic",
})


def _restore_silent_e(root, *, deduped=False):
    if deduped:
        return root
    if root in _SILENT_E_ROOTS:
        return root + "e"
    if len(root) >= 4 and root not in _SILENT_E_EXCEPTIONS and root.endswith(_SILENT_E_SUFFIXES):
        return root + "e"
    return root


def _stem(word):
    if len(word) < 4 or not word.isascii():
        return word
    if word in _PRESERVE_TRAILING_S:
        return word
    if word in _ACRONYM_PLURALS:
        return _ACRONYM_PLURALS[word]
    if word in _IE_PLURALS:
        return word[:-1]
    if len(word) == 4:
        if word.endswith("s") and not word.endswith(("ss", "us", "is", "as")):
            return word[:-1]
        return word
    if word.endswith("ies") and len(word) > 5:
        return word[:-3] + "y"
    if word.endswith("ing"):
        root = word[:-3]
        if len(root) >= 2:
            deduped = False
            if len(root) >= 4 and root[-1] == root[-2] and root[-1] in _DEDUPE_CONSONANTS:
                root = root[:-1]
                deduped = True
            if len(root) >= 4 or root in _SILENT_E_ROOTS:
                return _restore_silent_e(root, deduped=deduped)
    if word.endswith("ed"):
        root = word[:-2]
        if len(root) >= 2:
            deduped = False
            if len(root) >= 4 and root[-1] == root[-2] and root[-1] in _DEDUPE_CONSONANTS:
                root = root[:-1]
                deduped = True
            if len(root) >= 4 or root in _SILENT_E_ROOTS:
                return _restore_silent_e(root, deduped=deduped)
    if word.endswith(_ES_ENDINGS) and len(word) >= 6:
        return word[:-2]
    if word.endswith("s") and not word.endswith(("ss", "us", "is", "as")) and len(word) >= 5:
        return word[:-1]
    return word


def _raw_words(value):
    normalized = unicodedata.normalize("NFKC", value or "").casefold()
    return re.findall(r"[^\W_]+", normalized)


def words(value):
    return [_stem(word) for word in _raw_words(value) if word not in STOP]


def positive_query(query):
    nfkc = unicodedata.normalize("NFKC", query or "")
    normalized = _NEGATION_PARENTHETICAL_RE.sub(r"\1 ", nfkc)
    return _NEGATION_SPAN_RE.sub(" ", normalized)


_positive_query = positive_query


def phrase_in(phrase, text):
    needle = " ".join(_raw_words(phrase))
    return bool(needle and f" {needle} " in f" {' '.join(_raw_words(text))} ")


def search(items, query):
    positive_q = _positive_query(query)
    terms = set(words(positive_q))
    if not terms:
        return []
    docs = []
    for item in items:
        title = words(item["id"]) + words(item.get("name"))
        description = words(item.get("description"))
        triggers = [word for trigger in item.get("positive_triggers", []) for word in words(trigger)]
        docs.append(Counter(title * 2 + description + triggers))
    lengths = [sum(doc.values()) for doc in docs]
    average = sum(lengths) / max(1, len(docs)) or 1
    weights = {}
    for word in sorted(terms):
        df = sum(word in doc for doc in docs)
        weights[word] = max(0.55, log(1 + (len(docs) - df + 0.5) / (df + 0.5)))
    hits = []
    for item, doc, length in zip(items, docs, lengths):
        matched = sorted(terms.intersection(doc))
        trigger = next((value for value in item.get("positive_triggers", []) if phrase_in(value, positive_q)), None)
        if not matched and not trigger:
            continue
        scale = 1.2 * (0.25 + 0.75 * length / average)
        score = sum(weights[word] * doc[word] * 2.2 / (doc[word] + scale) for word in matched)
        if trigger:
            score += 6
        strong = bool(
            trigger
            or (len(matched) >= 2 and len(matched) / len(terms) >= 0.5 and score >= 1.45)
            or (len(matched) >= 3 and score >= 5.0)
        )
        hits.append({"item": item, "score": round(score, 6), "matched": matched, "trigger": trigger,
                     "strong": strong})
    return sorted(hits, key=lambda hit: (-hit["score"], hit["item"]["id"]))
