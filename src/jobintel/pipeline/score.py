"""Gates, then a 0–100 score with the reasons spelled out.

Gates are hard rules from the profile: a job that fails one is kept as a
near-miss, with the reason, but never shortlisted. The score only orders jobs
that pass. Weights are deliberately simple and visible; the weekly review
(Phase 5) is where they get tuned against real reply rates.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import datetime

from jobintel.pipeline.classify import skill_hits, staffing_signal, usd_per_hour
from jobintel.profile.models import Preferences
from jobintel.text import company_key

WEIGHTS = {"fit": 40, "pay": 15, "fresh": 15, "india": 15, "verify": 10, "level": 5}
_FAMILY_BONUS = {"backend": 10, "ai": 10, "fullstack": 10, "founding": 10, "general": 6, "platform": 4}


@dataclass(frozen=True)
class JobView:
    title: str
    role_family: str
    seniority: str
    min_years: int | None
    india_eligibility: str
    india_reason: str
    pay_min: float | None
    pay_max: float | None
    pay_currency: str | None
    pay_period: str | None
    posted_at: datetime | None
    verify_status: str
    description: str
    employment_type: str | None = None
    location_text: str | None = None
    company: str = ""


@dataclass
class ScoreResult:
    passed: bool
    tier: str | None
    score: int
    reasons: list[str] = field(default_factory=list)
    failed: list[str] = field(default_factory=list)

    def to_json(self) -> dict:
        return {"reasons": self.reasons, "failed": self.failed}


def _floor_usd_per_hour(prefs: Preferences, tier: str, employment_type: str | None = None) -> float | None:
    """The tier's pay floor in USD/h. Internships use the monthly floor, full-time roles the
    yearly one; contracts and unknown types use the most lenient floor."""
    policy = prefs.tiers.get(tier)
    if policy is None or not policy.floors:
        return None
    kind = (employment_type or "").lower().replace("_", " ").replace("-", " ")
    wanted = "month" if "intern" in kind else "year" if "full" in kind else None
    floors = [f for f in policy.floors if f.period == wanted] or list(policy.floors)
    values = [usd_per_hour(f.amount, f.currency, f.period, prefs) for f in floors]
    values = [v for v in values if v is not None]
    return min(values) if values else None


def score_job(job: JobView, prefs: Preferences, now: datetime, tier: str = "A") -> ScoreResult:
    failed: list[str] = []
    reasons: list[str] = []
    policy = prefs.tiers[tier]

    # ---- gates
    if job.role_family not in prefs.accept_role_families:
        failed.append(f"role type '{job.role_family}' is not targeted")
    if job.seniority == "senior":
        failed.append("senior-level title")
    if job.min_years is not None and job.min_years > prefs.max_years_required:
        failed.append(f"asks for {job.min_years}+ years")
    if policy.require_india_eligible and job.india_eligibility == "no":
        failed.append(job.india_reason)
    if job.company and company_key(job.company) in {company_key(c) for c in prefs.avoid_companies}:
        failed.append("company is on your avoid list")
    if job.verify_status == "dead":
        failed.append("listing is closed")

    pay_high = usd_per_hour(job.pay_max or job.pay_min, job.pay_currency, job.pay_period, prefs)
    floor = _floor_usd_per_hour(prefs, tier, job.employment_type)
    if pay_high is not None and floor is not None and policy.hard_cut_when_stated and pay_high < floor:
        failed.append(f"pays about ${pay_high:.0f}/h, under the ${floor:.0f}/h floor")

    # ---- score
    text = f"{job.title}\n{job.description}"
    strong = skill_hits(text, prefs.skills.strong)
    ok = skill_hits(text, prefs.skills.ok)
    avoid = skill_hits(text, prefs.skills.avoid)
    fit = _FAMILY_BONUS.get(job.role_family, 0) + 6 * len(strong) + 3 * len(ok) - 5 * len(avoid)
    staffing = staffing_signal(job.company, job.description)
    if staffing:
        fit -= 15
        reasons.append(staffing)
    fit = max(0, min(WEIGHTS["fit"], fit))
    if strong:
        reasons.append(f"matches {', '.join(strong[:6])}")
    if avoid:
        reasons.append(f"also wants {', '.join(avoid[:4])}")

    if pay_high is None:
        pay = 7
        if job.pay_currency and job.pay_currency.upper() not in prefs.usd_rates:
            reasons.append(f"pay in {job.pay_currency}, no exchange rate set")
        else:
            reasons.append("pay not stated")
    elif tier != "A":  # Indian pay band: judged against the tier's floors, shown in rupees
        pay = WEIGHTS["pay"] if floor is None or pay_high >= floor * 1.5 else 10
        amount = job.pay_max or job.pay_min
        symbol = "₹" if (job.pay_currency or "").upper() == "INR" else f"{job.pay_currency} "
        reasons.append(f"pays up to {symbol}{amount:,.0f}/{job.pay_period}")
    elif pay_high >= prefs.target_usd_per_hour:
        pay = WEIGHTS["pay"]
        reasons.append(f"pays up to about ${pay_high:.0f}/h")
    else:
        pay = 10
        reasons.append(f"pays up to about ${pay_high:.0f}/h (under the ${prefs.target_usd_per_hour:.0f}/h target)")

    age = (now - job.posted_at).total_seconds() / 86400 if job.posted_at else None
    if age is None:
        fresh = 5
    elif age <= 3:
        fresh = 15
    elif age <= 7:
        fresh = 12
    elif age <= 14:
        fresh = 8
    elif age <= prefs.stale_after_days:
        fresh = 4
    else:
        fresh = 0
    if age is not None:
        reasons.append(f"posted {max(0, int(age))} day(s) ago")

    india = {"yes": 12, "unknown": 5, "no": 0}[job.india_eligibility]
    if job.india_eligibility == "yes" and re.search(r"india|apac|asia", job.location_text or "", re.I):
        india = 15
    reasons.append(job.india_reason)

    verify = {"verified": 10, "unverified": 5, "suspect": 0, "dead": 0}[job.verify_status]
    level = {"junior": 5, "unknown": 3, "mid": 2, "senior": 0}.get(job.seniority, 0)

    total = fit + pay + fresh + india + verify + level
    passed = not failed
    return ScoreResult(passed=passed, tier=tier, score=int(total), reasons=reasons, failed=failed)
