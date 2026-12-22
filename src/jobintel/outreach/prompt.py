"""Build the drafting request: everything the writer may use, and nothing else.

The writer (a model, or you via `jobintel draft prompt`) gets:
- the job and company as listed,
- the contact,
- only the facts this audience may see (CHECK facts only for startups, never HOLD/AVOID),
- the profile's own story bank, style guide and templates (sections named in preferences).
It must return a subject, a markdown body and the keys of the facts it used.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobintel.profile.models import Audience, Fact, Preferences

MAX_JOB_CHARS = 6000

TOOL_SCHEMA = {
    "name": "save_draft",
    "description": "Save the finished cold email.",
    "input_schema": {
        "type": "object",
        "properties": {
            "subject": {"type": "string", "description": "Role plus an honest one-line angle."},
            "body_markdown": {
                "type": "string",
                "description": "Greeting and body only, no sign-off. Links only as [text](url).",
            },
            "fact_keys": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Keys of every fact the email relies on.",
            },
        },
        "required": ["subject", "body_markdown", "fact_keys"],
    },
}


@dataclass(frozen=True)
class DraftRequest:
    opportunity_id: int
    tier: str
    audience: Audience
    application: str  # intern | fulltime
    company: str
    title: str
    location: str | None
    employment_type: str | None
    pay_text: str | None
    india_eligibility: str
    job_text: str
    contact_name: str | None
    contact_email: str
    contact_source: str
    facts: tuple[Fact, ...]
    writing_guide: str
    links: dict[str, str]


def audience_for_tier(tier: str) -> Audience:
    return "bigtech" if tier == "C" else "startup"


def application_for(employment_type: str | None, title: str) -> str:
    text = f"{employment_type or ''} {title}".lower()
    return "intern" if "intern" in text else "fulltime"


def extract_sections(source_md: str, numbers: tuple[str, ...]) -> str:
    """Pull '## N. ...' sections out of source.md, in order, verbatim."""
    parts = re.split(r"(?m)^(?=## \d+\.)", source_md)
    keep = [p for p in parts if any(p.startswith(f"## {n}.") for n in numbers)]
    return "\n".join(p.strip() for p in keep)


def contact_first_name(name: str | None, email: str) -> str | None:
    """A real first name only when we have one; never invent one from a role inbox."""
    if name and " " in name.strip():
        return name.strip().split()[0].capitalize()
    local = email.split("@", 1)[0]
    # Only "first.last@" is trusted to carry a first name; "jsmith@" or "sam@" is not.
    if re.fullmatch(r"[a-z]{3,}\.[a-z]{2,}", local) and local.split(".")[0] not in _ROLE_WORDS:
        return local.split(".")[0].capitalize()
    return None


_ROLE_WORDS = {
    "founders", "founder", "ceo", "cto", "hiring", "jobs", "careers", "career", "talent", "team", "hello",
    "hi", "contact", "info", "people", "hr", "join", "work", "recruiting", "office", "general",
}  # fmt: skip


SYSTEM = """You write one cold email from {candidate} to a company that is hiring.

Hard rules (a deterministic checker rejects drafts that break them):
1. Use ONLY the facts listed under FACTS. Keep their numbers and wording; you may shorten a fact,
   never add to it. Do not mention any employer, metric, tool, user count or result that is not in a fact.
2. Every number you write must appear in a fact, the job listing, or the style guide.
3. Follow the STYLE GUIDE and TEMPLATES below: they are the candidate's own rules for tone and format.
4. Body under 150 words. Markdown only: short paragraphs, optional "- " bullets, links only as
   [descriptive text](url) using the LINKS given. No raw URLs.
5. Start with "Hi {{first name}}," if a first name is given below, otherwise "Hi {{company}} team,".
   Do not write a sign-off or signature; it is added automatically.
6. Subject: the role plus an honest one-line angle tied to their product. No clickbait.
7. If the job's India eligibility is "unknown", ask in one short line whether they hire from India.
8. Never invent familiarity, urgency, or praise you can't back with something in the listing.
Return the result with the save_draft tool, listing every fact key you used."""


def build_messages(req: DraftRequest, candidate: str) -> tuple[str, str]:
    facts = "\n".join(f"- {f.key} [{f.label}]: {' '.join(f.text.split())}" for f in req.facts)
    links = "\n".join(f"- {k}: {v}" for k, v in req.links.items())
    first = contact_first_name(req.contact_name, req.contact_email)
    user = f"""JOB
Company: {req.company}
Title: {req.title}
Location: {req.location or "not stated"} | India eligibility: {req.india_eligibility}
Type: {req.employment_type or "not stated"} | Pay: {req.pay_text or "not stated"}
Listing:
{req.job_text[:MAX_JOB_CHARS]}

CONTACT
Email: {req.contact_email} ({req.contact_source})
First name: {first or "unknown"}

AUDIENCE: {req.audience} | APPLICATION: {req.application}

FACTS (the only claims you may make)
{facts}

LINKS
{links}

STYLE GUIDE, STORY BANK AND TEMPLATES (from the candidate's profile)
{req.writing_guide}
"""
    return SYSTEM.format(candidate=candidate), user


def allowed_facts(facts: tuple[Fact, ...], audience: Audience) -> tuple[Fact, ...]:
    return tuple(f for f in facts if f.usable_for(audience))


def links_from(prefs: Preferences) -> dict[str, str]:
    return dict(prefs.outreach.links)
