"""Typed view of the candidate profile.

The human-edited source of truth is `source.md`. `facts.yaml` is the structured
fact bank the generators read; every approved bullet in it must appear in
`source.md`, which `check_drift` enforces. `preferences.yaml` holds tiers,
floors and quotas.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

Label = Literal["PROOF", "STATED", "CHECK", "HOLD", "AVOID"]
Audience = Literal["startup", "bigtech", "hr", "gig"]
Master = Literal["backend", "ai", "fullstack", "bigtech", "founders_office"]
FactKind = Literal["bullet", "metric", "achievement", "headline", "one_liner", "project_line"]

ALL_AUDIENCES: tuple[Audience, ...] = ("startup", "bigtech", "hr", "gig")


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class Fact(_Strict):
    key: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    kind: FactKind
    text: str
    label: Label
    section: str
    role: str | None = None
    audiences: tuple[Audience, ...] = ALL_AUDIENCES
    masters: tuple[Master, ...] = ()
    verbatim: bool = True  # must appear word for word in source.md

    @field_validator("text")
    @classmethod
    def _no_blank(cls, v: str) -> str:
        if not v.strip():
            raise ValueError("fact text is empty")
        return v.strip()

    def usable_for(self, audience: Audience) -> bool:
        """Label rules from §0.1 of the profile source."""
        if self.label in ("HOLD", "AVOID"):
            return False
        if self.label == "CHECK" and audience != "startup":
            return False
        return audience in self.audiences


class FactBank(_Strict):
    profile_version: str
    candidate: str
    facts: tuple[Fact, ...]

    @field_validator("facts")
    @classmethod
    def _unique_keys(cls, facts: tuple[Fact, ...]) -> tuple[Fact, ...]:
        seen: set[str] = set()
        dupes: set[str] = set()
        for fact in facts:
            (dupes if fact.key in seen else seen).add(fact.key)
        if dupes:
            raise ValueError(f"duplicate fact keys: {sorted(dupes)}")
        return facts

    def get(self, key: str) -> Fact:
        for fact in self.facts:
            if fact.key == key:
                return fact
        raise KeyError(key)

    def select(
        self,
        audience: Audience,
        master: Master | None = None,
        kind: FactKind | None = None,
    ) -> list[Fact]:
        return [
            f
            for f in self.facts
            if f.usable_for(audience) and (master is None or master in f.masters) and (kind is None or f.kind == kind)
        ]


class PayFloor(_Strict):
    amount: float
    currency: str
    period: Literal["hour", "month", "year"]


class TierPolicy(_Strict):
    name: str
    daily_quota: int = Field(ge=0)
    floors: tuple[PayFloor, ...] = ()
    hard_cut_when_stated: bool = True
    require_india_eligible: bool = False


RoleFamily = Literal[
    "backend",
    "ai",
    "fullstack",
    "platform",
    "founding",
    "general",
    "frontend",
    "mobile",
    "data",
    "qa",
    "support",
    "gig",
    "other",
]


class SourceSettings(_Strict):
    enabled: tuple[str, ...] = ("himalayas", "remotive", "remoteok", "hn")
    country: str = "India"  # where you can legally work from; Himalayas includes worldwide jobs
    search_terms: tuple[str, ...] = ("backend engineer", "software engineer", "full stack engineer")


class SkillWeights(_Strict):
    """Keywords matched against job text. Strong and ok raise fit; avoid lowers it."""

    strong: tuple[str, ...] = ()
    ok: tuple[str, ...] = ()
    avoid: tuple[str, ...] = ()


class OutreachSettings(_Strict):
    engine: Literal["anthropic", "manual"] = "manual"
    model: str = "claude-sonnet-5-5"
    writing_sections: tuple[str, ...] = ()  # "## N." sections of source.md given to the writer
    links: dict[str, str] = Field(default_factory=dict)
    signature: str = ""
    default_resume: str | None = None  # path inside the profile folder
    attachment_name: str = "Resume.pdf"
    drafts_per_run: int = Field(default=5, ge=0, le=30)


class Preferences(_Strict):
    tiers: dict[Literal["A", "B", "C"], TierPolicy]
    max_emails_per_day: int = Field(ge=1, le=50)
    follow_up_after_working_days: tuple[int, int] = (5, 7)
    pattern_emails_allowed_tiers: tuple[Literal["A", "B", "C"], ...] = ("A", "B")
    target_usd_per_hour: float = Field(default=20.0, gt=0)
    max_years_required: int = Field(default=3, ge=0)
    accept_role_families: tuple[RoleFamily, ...] = (
        "backend",
        "ai",
        "fullstack",
        "platform",
        "founding",
        "general",
    )
    usd_rates: dict[str, float] = Field(default_factory=lambda: {"USD": 1.0})  # units per 1 USD
    sources: SourceSettings = SourceSettings()
    skills: SkillWeights = SkillWeights()
    outreach: OutreachSettings = OutreachSettings()
    stale_after_days: int = Field(default=30, ge=1)
    avoid_companies: tuple[str, ...] = ()  # names; matched by normalised key
