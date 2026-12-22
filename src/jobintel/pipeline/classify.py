"""Turn a posting's free text into the few facts the gates and the score need.

All functions are pure and conservative: when the text doesn't say, the answer
is "unknown", never a guess.
"""

from __future__ import annotations

import re
from collections.abc import Sequence

from jobintel.profile.models import Preferences

# ---------------------------------------------------------------- role family

_FAMILY_RULES: list[tuple[str, re.Pattern[str]]] = [
    # AI-training gigs are side income in the profile, never the SDE search (profile §3, §17)
    ("gig", re.compile(r"\b(?:ai trainer|trainer|annotat\w*|data label\w*|rater|evaluator|task author)\b", re.I)),
    (
        "support",
        re.compile(r"\b(?:support|customer success|helpdesk|help desk|technical account|implementation)\b", re.I),
    ),
    ("qa", re.compile(r"\b(?:qa|quality assurance|test(?:ing)? engineer|sdet|tester)\b", re.I)),
    ("mobile", re.compile(r"\b(?:ios|android|flutter|react native|mobile)\b", re.I)),
    ("data", re.compile(r"\b(?:data scien\w*|data analyst|analytics|data engineer|bi developer)\b", re.I)),
    ("founding", re.compile(r"\bfounding (?:engineer|developer|swe)\b", re.I)),
    (
        "ai",
        re.compile(
            r"\b(?:ai|ml|llm|genai|gen ai|machine learning|applied ai|agent(?:ic)?|forward deployed)\b"
            r".{0,30}\b(?:engineer(?:ing)?|developer)\b|\b(?:ai|llm) (?:engineer|developer)\b",
            re.I,
        ),
    ),
    ("fullstack", re.compile(r"\bfull[\s-]?stack\b", re.I)),
    ("frontend", re.compile(r"\b(?:front[\s-]?end|ui engineer|react developer|web designer)\b", re.I)),
    (
        "backend",
        re.compile(r"\b(?:back[\s-]?end|server[\s-]side|api|node(?:\.js)?|typescript|python|golang)\b", re.I),
    ),
    ("platform", re.compile(r"\b(?:platform|devops|sre|site reliability|infrastructure|cloud)\b", re.I)),
    (
        "general",
        re.compile(r"\b(?:software (?:engineer|developer)|sde|swe|developer|programmer|engineer(?:ing)?)\b", re.I),
    ),
]

_NON_ENGINEERING = re.compile(
    r"\b(?:sales|marketing|recruit\w*|designer|account (?:executive|manager)|customer success|"
    r"support specialist|writer|copywriter|product manager|project manager|hr|finance|legal)\b",
    re.I,
)


def role_family(title: str) -> str:
    if _NON_ENGINEERING.search(title) and not re.search(r"\bengineer|developer\b", title, re.I):
        return "other"
    for family, pattern in _FAMILY_RULES:
        if pattern.search(title):
            return family
    return "other"


# ---------------------------------------------------------------- seniority

_SENIOR = re.compile(
    r"\b(?:senior|sr\.?|staff|principal|lead|manager|director|head of|vp|vice president|chief|cto|architect|"
    r"distinguished|expert)\b",
    re.I,
)
_JUNIOR = re.compile(
    r"\b(?:intern(?:ship)?|junior|jr\.?|entry[\s-]level|graduate|new grad|associate|trainee|early career|"
    r"apprentice|fresher)\b",
    re.I,
)
_LEVEL = re.compile(r"\b(?:i{2,3}|iv|v|l[4-9]|e[5-9]|sde[\s-]?(?:2|3|ii|iii))\b", re.I)


def seniority(title: str, hints: Sequence[str] = ()) -> str:
    if _SENIOR.search(title) or _LEVEL.search(title):
        return "senior"
    if _JUNIOR.search(title):
        return "junior"
    lowered = {h.lower() for h in hints}
    if lowered & {"senior", "manager", "director", "executive"} and not lowered & {
        "entry-level",
        "mid-level",
    }:
        return "senior"
    if "entry-level" in lowered:
        return "junior"
    if "mid-level" in lowered:
        return "mid"
    return "unknown"


_YEARS = re.compile(
    r"(?P<n>\d{1,2})\s*\+?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*(?:years?|yrs?)\b(?P<ctx>[^.\n]{0,60})",
    re.I,
)


def min_years_required(text: str) -> int | None:
    """The strictest 'N+ years of experience' requirement in the text, if any."""
    found = [
        int(m["n"])
        for m in _YEARS.finditer(text)
        if re.search(r"experience|professional|industry|hands-on|working", m["ctx"], re.I) and int(m["n"]) <= 20
    ]
    return max(found) if found else None


# ---------------------------------------------------------------- India eligibility

_INDIA_YES = re.compile(r"\b(?:india|indian|apac|asia(?:-pacific)?|south asia|ist|utc\s*\+\s*5:?30)\b", re.I)
_WORLDWIDE = re.compile(
    r"\b(?:worldwide|anywhere|global(?:ly)?|all countries|any country|work from anywhere|international)\b",
    re.I,
)
_RESTRICTED = re.compile(
    r"\b(?:us|usa|u\.s\.?|united states|north america|canada|uk|united kingdom|europe|eu|emea|latam|"
    r"latin america|americas|germany|france|spain|brazil|mexico|australia|new zealand|oceania|anz)\b"
    r"|\b(?:us|usa|uk|eu)[\s-]?(?:only|based)\b",
    re.I,
)


def india_eligibility(
    location_text: str | None,
    restrictions: Sequence[str] | None = None,
    timezone_offsets: Sequence[float] | None = None,
) -> tuple[str, str]:
    """('yes' | 'no' | 'unknown', why)."""
    if timezone_offsets and not any(2.0 <= tz <= 9.5 for tz in timezone_offsets):
        return "no", f"timezones {list(timezone_offsets)} exclude IST"
    if restrictions is not None:
        if not restrictions:
            return "yes", "worldwide (no country restriction)"
        if any("india" in r.lower() for r in restrictions):
            return "yes", "India listed"
        return "no", f"limited to {', '.join(restrictions[:4])}"
    text = (location_text or "").strip()
    if not text:
        return "unknown", "no location stated"
    if _INDIA_YES.search(text):
        return "yes", f"location: {text[:60]}"
    if _WORLDWIDE.search(text):
        return "yes", f"location: {text[:60]}"
    if _RESTRICTED.search(text):
        return "no", f"location: {text[:60]}"
    return "unknown", f"location unclear: {text[:60]}"


# ---------------------------------------------------------------- pay

_HOURS = {"hour": 1.0, "week": 40.0, "fortnight": 80.0, "month": 2080.0 / 12, "year": 2080.0}


def usd_per_hour(amount: float | None, currency: str | None, period: str | None, prefs: Preferences) -> float | None:
    if amount is None or amount <= 0 or not currency or not period:
        return None
    rate = prefs.usd_rates.get(currency.upper())
    hours = _HOURS.get(period)
    if rate is None or hours is None:
        return None
    return amount / rate / hours


# ---------------------------------------------------------------- skills


def skill_hits(text: str, keywords: Sequence[str]) -> list[str]:
    hits = []
    for kw in keywords:
        pattern = r"(?<![\w.])" + re.escape(kw) + r"(?![\w])"
        if re.search(pattern, text, re.I):
            hits.append(kw)
    return hits


# ---------------------------------------------------------------- staffing / outsourcing

_STAFFING = re.compile(
    r"\b(?:staffing|outsourc\w*|virtual assistants?|recruitment (?:agency|firm)|placement agency|"
    r"talent (?:agency|marketplace)|nearshore|offshore (?:team|staff\w*)|body ?shop|on behalf of (?:our|a) client)\b",
    re.I,
)


_AGENCY_NAME = re.compile(r"\b(?:careers|recruit\w*|talent|staffing|hiring|placements?|manpower)\b", re.I)


def staffing_signal(company: str, text: str) -> str | None:
    """A short reason if the listing looks like a staffing or outsourcing firm, else None."""
    m = _STAFFING.search(f"{company}\n{text}") or _AGENCY_NAME.search(company)
    return f"looks like a staffing/outsourcing firm ('{m.group(0)}')" if m else None
