from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from jobintel.pipeline.classify import (
    india_eligibility,
    min_years_required,
    role_family,
    seniority,
    usd_per_hour,
)
from jobintel.pipeline.score import JobView, score_job
from jobintel.pipeline.verify import decide, find_ats
from jobintel.profile.models import PayFloor, Preferences, SkillWeights, TierPolicy
from jobintel.text import company_key, find_emails, parse_salary, title_key

NOW = datetime(2026, 12, 9, 12, tzinfo=UTC)


@pytest.fixture
def prefs() -> Preferences:
    return Preferences(
        tiers={
            "A": TierPolicy(
                name="remote",
                daily_quota=5,
                require_india_eligible=True,
                floors=(PayFloor(amount=16, currency="USD", period="hour"),),
            ),
            "B": TierPolicy(name="b", daily_quota=5),
            "C": TierPolicy(name="c", daily_quota=3),
        },
        max_emails_per_day=15,
        usd_rates={"USD": 1.0, "INR": 95.3},
        skills=SkillWeights(strong=("TypeScript", "Node.js", "PostgreSQL"), ok=("Python",), avoid=("Java",)),
    )


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Backend Engineer (Node.js)", "backend"),
        ("Full Stack Developer", "fullstack"),
        ("AI Engineer", "ai"),
        ("Founding Engineer", "founding"),
        ("Software Engineer", "general"),
        ("Frontend Engineer", "frontend"),
        ("iOS Developer", "mobile"),
        ("Data Scientist", "data"),
        ("Sales Manager", "other"),
        ("Site Reliability Engineer", "platform"),
    ],
)
def test_role_family(title, family):
    assert role_family(title) == family


@pytest.mark.parametrize(
    ("title", "hints", "level"),
    [
        ("Senior Backend Engineer", [], "senior"),
        ("Software Engineer II", [], "senior"),
        ("Backend Intern", [], "junior"),
        ("Backend Engineer", ["Mid-level"], "mid"),
        ("Backend Engineer", ["Entry-level"], "junior"),
        ("Backend Engineer", [], "unknown"),
    ],
)
def test_seniority(title, hints, level):
    assert seniority(title, hints) == level


def test_min_years_needs_experience_context():
    assert min_years_required("3+ years of experience with Node, 1+ years experience with Go") == 3
    assert min_years_required("We have been around for 10 years.") is None
    assert min_years_required("2-4 years of professional experience") == 2


@pytest.mark.parametrize(
    ("text", "restrictions", "tz", "expected"),
    [
        (None, [], None, "yes"),
        (None, ["India"], None, "yes"),
        (None, ["United States"], None, "no"),
        (None, [], [-5, -8], "no"),
        ("Worldwide", None, None, "yes"),
        ("APAC", None, None, "yes"),
        ("USA only", None, None, "no"),
        ("Remote", None, None, "unknown"),
        ("REMOTE (Worldwide)", None, None, "yes"),
    ],
)
def test_india_eligibility(text, restrictions, tz, expected):
    assert india_eligibility(text, restrictions, tz)[0] == expected


def test_pay_normalisation(prefs):
    assert usd_per_hour(41600, "USD", "year", prefs) == pytest.approx(20)
    assert usd_per_hour(30000, "INR", "month", prefs) == pytest.approx(30000 / 95.3 / (2080 / 12))
    assert usd_per_hour(5000, "EUR", "month", prefs) is None  # no rate configured


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("$40,000 - $50,000", (40000, 50000, "USD", "year")),
        ("$90k-$120k", (90000, 120000, "USD", "year")),
        ("$35/hr", (35, 35, "USD", "hour")),
        ("₹30,000 per month", (30000, 30000, "INR", "month")),
        ("competitive", (None, None, None, None)),
    ],
)
def test_parse_salary(text, expected):
    assert parse_salary(text) == expected


def test_keys_and_emails():
    assert company_key("Orbit Payments Inc.") == company_key("orbit payments")
    assert title_key("Backend Engineer (Remote)") == title_key("Backend Engineer")
    assert find_emails("write to jobs [at] acme [dot] dev or Hi@Acme.dev.") == [
        "jobs@acme.dev",
        "hi@acme.dev",
    ]


def _job(**kw) -> JobView:
    base = {
        "title": "Backend Engineer",
        "role_family": "backend",
        "seniority": "unknown",
        "min_years": None,
        "india_eligibility": "yes",
        "india_reason": "open to India (Worldwide)",
        "pay_min": None,
        "pay_max": None,
        "pay_currency": None,
        "pay_period": None,
        "posted_at": NOW - timedelta(days=2),
        "verify_status": "unverified",
        "description": "TypeScript, Node.js and PostgreSQL",
        "location_text": "Worldwide",
    }
    base.update(kw)
    return JobView(**base)


def test_good_job_passes_with_reasons(prefs):
    result = score_job(_job(), prefs, NOW)
    assert result.passed and result.tier == "A"
    assert any("TypeScript" in r for r in result.reasons)
    assert 0 < result.score <= 100


@pytest.mark.parametrize(
    ("override", "reason"),
    [
        ({"seniority": "senior"}, "senior"),
        ({"min_years": 5}, "5+ years"),
        ({"india_eligibility": "no", "india_reason": "not open to India (USA only)"}, "USA only"),
        ({"role_family": "mobile"}, "mobile"),
        ({"pay_max": 10, "pay_currency": "USD", "pay_period": "hour"}, "floor"),
        ({"verify_status": "dead"}, "closed"),
    ],
)
def test_gates(prefs, override, reason):
    result = score_job(_job(**override), prefs, NOW)
    assert not result.passed
    assert any(reason in f for f in result.failed), result.failed


def test_unknown_pay_is_not_a_gate(prefs):
    assert score_job(_job(pay_max=None), prefs, NOW).passed


def test_verified_fresh_india_job_outranks_stale_unknown(prefs):
    best = score_job(_job(verify_status="verified", location_text="India"), prefs, NOW).score
    worse = score_job(
        _job(posted_at=NOW - timedelta(days=25), india_eligibility="unknown", india_reason="unclear"),
        prefs,
        NOW,
    ).score
    assert best > worse


def test_avoid_skills_lower_fit(prefs):
    plain = score_job(_job(), prefs, NOW).score
    with_java = score_job(_job(description="TypeScript, Node.js and PostgreSQL, Java"), prefs, NOW).score
    assert with_java < plain


def test_find_ats_and_decide():
    ref = find_ats("Apply: https://boards.greenhouse.io/orbitpayments/jobs/4012345?gh_src=x")
    assert (ref.kind, ref.org, ref.job_id) == ("greenhouse", "orbitpayments", "4012345")
    lever = find_ats("https://jobs.lever.co/lexa/8f14e45f-ceea-467a-9a36-dedd4bea2543/apply")
    assert lever.kind == "lever"
    assert decide(False, None, 1, 0, 30)[0] == "dead"
    assert decide(True, None, 40, 3, 30)[0] == "verified"
    assert decide(None, None, 40, 0, 30)[0] == "suspect"
    assert decide(None, None, 2, 2, 30)[0] == "suspect"
    assert decide(None, True, 2, 0, 30)[0] == "unverified"


# ---- fixes from the first live run (9 Dec 2026) --------------------------------


@pytest.mark.parametrize(
    ("title", "family"),
    [
        ("Technical Customer Support Engineer, APAC", "support"),
        ("AI-focused engineering roles", "ai"),
        ("Platform engineering roles", "platform"),
    ],
)
def test_role_family_live_run_cases(title, family):
    assert role_family(title) == family


def test_staffing_firms_rank_lower(prefs):
    plain = score_job(_job(), prefs, NOW)
    agency = score_job(
        _job(description="TypeScript, Node.js, PostgreSQL. Join our virtual assistants team."), prefs, NOW
    )
    assert agency.score < plain.score
    assert any("staffing" in r for r in agency.reasons)


def test_avoid_companies_is_a_gate(prefs):
    prefs = prefs.model_copy(update={"avoid_companies": ("Bad Example Corp",)})
    result = score_job(_job(company="Bad Example Corp"), prefs, NOW)
    assert not result.passed and "avoid list" in result.failed[0]


def test_long_country_lists_are_summarised():
    from jobintel.cli import short_location
    from jobintel.pipeline.store import location_label
    from jobintel.sources.base import Posting

    countries = [f"Country {i}" for i in range(40)] + ["India"]
    p = Posting(source="x", external_id="1", url="u", title="t", company_name="c", location_restrictions=countries)
    assert location_label(p) == "41 countries incl. India"
    assert short_location(", ".join(countries)) == "41 countries incl. India"
    assert short_location("Australia, India") == "Australia, India"


def test_india_only_or_inr_jobs_route_to_tier_b():
    from jobintel.pipeline.store import route_tier
    from jobintel.sources.base import Posting

    def p(**kw):
        return Posting(source="x", external_id="1", url="u", title="t", company_name="c", **kw)

    assert route_tier(p(location_restrictions=["India"])) == "B"
    assert route_tier(p(pay_currency="INR", location_restrictions=[])) == "B"
    assert route_tier(p(location_text="Remote (India)")) == "B"
    assert route_tier(p(location_restrictions=[])) == "A"
    assert route_tier(p(location_restrictions=["Australia", "India"])) == "A"


def test_floor_depends_on_employment_type():
    prefs = Preferences(
        tiers={
            "A": TierPolicy(name="a", daily_quota=5),
            "B": TierPolicy(
                name="b",
                daily_quota=5,
                floors=(
                    PayFloor(amount=30000, currency="INR", period="month"),
                    PayFloor(amount=1200000, currency="INR", period="year"),
                ),
            ),
            "C": TierPolicy(name="c", daily_quota=3),
        },
        max_emails_per_day=15,
        usd_rates={"USD": 1.0, "INR": 92.9},
    )
    rupees_70k = _job(pay_max=70000, pay_currency="INR", pay_period="month", location_text="India")
    contract = score_job(JobView(**{**rupees_70k.__dict__, "employment_type": "Contractor"}), prefs, NOW, tier="B")
    full_time = score_job(JobView(**{**rupees_70k.__dict__, "employment_type": "Full Time"}), prefs, NOW, tier="B")
    assert contract.passed  # ₹70k/month clears the ₹30k/month floor
    assert not full_time.passed  # ₹8.4 LPA is under the ₹12 LPA full-time floor


def test_agency_names_count_as_staffing(prefs):
    assert any("staffing" in r for r in score_job(_job(company="SME Careers"), prefs, NOW).reasons)
    assert not any("staffing" in r for r in score_job(_job(company="Orbit Payments"), prefs, NOW).reasons)


def test_ai_training_gigs_and_oceania():
    assert role_family("AI Trainer (SWE), Remote - Contract") == "gig"
    assert india_eligibility("Oceania")[0] == "no"
