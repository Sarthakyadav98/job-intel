from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from jobintel.lint import LintContext, lint, load_ruleset
from jobintel.profile import ProfileError, check_drift, load_profile
from jobintel.profile.loader import normalise, source_version


def test_example_profile_loads_without_drift(example_profile_dir):
    profile = load_profile(example_profile_dir)
    assert profile.source_version == "1.0"
    assert check_drift(profile) == []


def test_drift_is_detected_when_a_bullet_is_edited(example_profile_dir, tmp_path):
    copy = tmp_path / "profile"
    shutil.copytree(example_profile_dir, copy)
    facts = copy / "facts.yaml"
    facts.write_text(facts.read_text(encoding="utf-8").replace("40 minutes", "45 minutes"), encoding="utf-8")
    problems = check_drift(load_profile(copy))
    assert any("example-labs.report-job" in p for p in problems)


def test_version_mismatch_is_drift(example_profile_dir, tmp_path):
    copy = tmp_path / "profile"
    shutil.copytree(example_profile_dir, copy)
    src = copy / "source.md"
    src.write_text(src.read_text(encoding="utf-8").replace("version: 1.0", "version: 1.1"), encoding="utf-8")
    assert any("version" in p for p in check_drift(load_profile(copy)))


def test_missing_profile_is_a_clear_error(tmp_path):
    with pytest.raises(ProfileError):
        load_profile(tmp_path / "nope")


def test_check_facts_are_startup_only(example_profile_dir):
    bank = load_profile(example_profile_dir).facts
    fact = bank.get("metric.example-labs-users")
    assert fact.usable_for("startup")
    assert not fact.usable_for("bigtech")
    assert fact not in bank.select("bigtech")


def test_normalise_strips_markdown():
    assert normalise("**Cut** a `job`  from\n40") == "cut a job from 40"


def test_source_version_reads_front_matter():
    assert source_version("---\ntitle: x\nversion: 2.3\n---\nbody") == "2.3"
    assert source_version("no front matter") is None


# --- the candidate's own profile (skipped in CI) --------------------------------


def test_real_profile_has_no_drift(real_profile_dir):
    assert check_drift(load_profile(real_profile_dir)) == []


def test_real_usable_facts_pass_their_own_lint(real_profile_dir):
    """A fact the generator may use must never be blocked by the linter."""
    profile = load_profile(real_profile_dir)
    rules = load_ruleset(real_profile_dir)
    for fact in profile.facts.facts:
        for audience in fact.audiences:
            if not fact.usable_for(audience):
                continue
            for kind in ("resume", "email", "form"):
                report = lint(fact.text, LintContext(kind=kind, audience=audience), rules)
                assert report.ok, (fact.key, audience, kind, report.errors)


def test_real_hold_and_avoid_facts_are_never_selected(real_profile_dir):
    bank = load_profile(real_profile_dir).facts
    for audience in ("startup", "bigtech", "hr", "gig"):
        assert all(f.label not in ("HOLD", "AVOID") for f in bank.select(audience))


def test_every_master_has_material(real_profile_dir):
    bank = load_profile(real_profile_dir).facts
    for master in ("backend", "ai", "fullstack", "bigtech", "founders_office"):
        assert len(bank.select("bigtech" if master == "bigtech" else "startup", master=master)) >= 3, master


def test_personal_profile_is_git_ignored():
    gitignore = (Path(__file__).resolve().parents[1] / ".gitignore").read_text(encoding="utf-8")
    assert "/profile/" in gitignore.splitlines()
