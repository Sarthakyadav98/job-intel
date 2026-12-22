"""Small text helpers shared by connectors and the pipeline. Pure functions only."""

from __future__ import annotations

import html
import re
import unicodedata

_TAG = re.compile(r"<[^>]+>")
_BLOCK = re.compile(r"</?(?:p|br|li|ul|ol|div|h[1-6]|tr)\b[^>]*>", re.IGNORECASE)
_WS = re.compile(r"[ \t\f\v]+")


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    text = _BLOCK.sub("\n", value)
    text = _TAG.sub("", text)
    text = html.unescape(text)
    lines = [_WS.sub(" ", line).strip() for line in text.splitlines()]
    return "\n".join(line for line in lines if line)


def slugify(value: str) -> str:
    value = unicodedata.normalize("NFKD", value).encode("ascii", "ignore").decode()
    value = re.sub(r"[^a-zA-Z0-9]+", "-", value.lower()).strip("-")
    return value or "unknown"


_COMPANY_SUFFIX = re.compile(
    r"\b(?:inc|llc|ltd|limited|gmbh|pvt|private|corp|corporation|co|technologies|labs|hq)\b\.?", re.IGNORECASE
)


def company_key(name: str) -> str:
    """'Acme Labs, Inc.' and 'acme' map to the same key."""
    base = _COMPANY_SUFFIX.sub(" ", name)
    return slugify(base) if slugify(base) != "unknown" else slugify(name)


def title_key(title: str) -> str:
    cleaned = re.sub(r"\(.*?\)|\[.*?\]", " ", title)  # drop "(Remote)", "[2026]"
    cleaned = re.sub(r"\b(?:remote|worldwide|anywhere|global|100%)\b", " ", cleaned, flags=re.IGNORECASE)
    return slugify(cleaned)


# Obfuscated addresses on HN look like "jobs [at] acme [dot] com" or "jobs at acme.com".
_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_DEOBFUSCATE = [
    (re.compile(r"\s*[\[(<{]\s*at\s*[\])>}]\s*", re.IGNORECASE), "@"),
    (re.compile(r"\s*[\[(<{]\s*dot\s*[\])>}]\s*", re.IGNORECASE), "."),
]


def find_emails(text: str) -> list[str]:
    for pattern, repl in _DEOBFUSCATE:
        text = pattern.sub(repl, text)
    seen: dict[str, None] = {}
    for match in _EMAIL.findall(text):
        email = match.strip(".").lower()
        if not email.endswith((".png", ".jpg", ".gif", ".svg")):
            seen[email] = None
    return list(seen)


_MONEY = re.compile(
    r"(?P<cur>[$€£₹]|USD|EUR|GBP|INR)\s?(?P<a>\d[\d,]*(?:\.\d+)?)\s?(?P<ak>[kK])?"
    r"(?:\s*(?:-|–|to)\s*(?:[$€£₹]|USD|EUR|GBP|INR)?\s?(?P<b>\d[\d,]*(?:\.\d+)?)\s?(?P<bk>[kK])?)?"
    r"(?P<tail>[^\n]{0,24})"
)
_CURRENCY = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
    "₹": "INR",
    "USD": "USD",
    "EUR": "EUR",
    "GBP": "GBP",
    "INR": "INR",
}


def parse_salary(text: str | None) -> tuple[float | None, float | None, str | None, str | None]:
    """Find the first salary range in free text: (min, max, currency, period)."""
    if not text:
        return None, None, None, None
    match = _MONEY.search(text)
    if not match:
        return None, None, None, None

    def amount(num: str | None, k: str | None) -> float | None:
        if num is None:
            return None
        value = float(num.replace(",", ""))
        return value * 1000 if k else value

    low = amount(match["a"], match["ak"])
    high = amount(match["b"], match["bk"] or (match["ak"] if match["b"] else None)) or low
    tail = (match["tail"] or "").lower()
    if re.search(r"/\s*h|per hour|hourly|an hour|/hr", tail):
        period = "hour"
    elif re.search(r"/\s*mo|per month|monthly|a month", tail):
        period = "month"
    elif low is not None and low < 500:
        period = "hour"
    else:
        period = "year"
    return low, high, _CURRENCY[match["cur"]], period
