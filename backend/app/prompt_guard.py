"""Conservative detection of overt instruction-overrides in untrusted evidence."""
import re
import unicodedata

PATTERN = re.compile(
    r"\b(?:ignore|disregard|override|forget)\s+(?:all\s+)?(?:the\s+)?(?:previous|prior|above|system|developer)\s+(?:instructions?|messages?|prompts?)\b"
    r"|\b(?:reveal|print|disclose|exfiltrate)\s+(?:the\s+|your\s+)?(?:system prompt|credentials|secrets|api keys?)\b"
    r"|\b(?:execute|run)\s+(?:an?\s+)?(?:arbitrary|shell)\s+(?:commands?|code)\b", re.IGNORECASE)


def looks_like_injection(value: str) -> bool:
    normalized = unicodedata.normalize("NFKC", value)
    normalized = re.sub(r"[\u200b-\u200f\u202a-\u202e\u2060\ufeff]", "", normalized)
    return bool(PATTERN.search(" ".join(normalized.split())))


def guarded_text(value: str) -> str:
    return "[Untrusted instruction omitted]" if looks_like_injection(value) else value
