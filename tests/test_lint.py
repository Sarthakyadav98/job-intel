from __future__ import annotations

import pytest
import yaml

from jobintel.lint import LintContext, Rule, RuleSet, lint, load_ruleset
from jobintel.lint.rules import DEFAULT_RULES_PATH, load_rules

RESUME_BIGTECH = LintContext(kind="resume", audience="bigtech", application="intern")
EMAIL_STARTUP = LintContext(kind="email", audience="startup", application="intern")


def ids(report) -> set[str]:
    return {f.rule_id for f in report.findings}


# --- generic rules (no personal data needed) -----------------------------------


def test_default_rules_load_and_compile():
    rules = load_rules(DEFAULT_RULES_PATH)
    assert rules.rules
    for rule in rules.rules:
        assert rule.regex.pattern == rule.pattern


@pytest.mark.parametrize(
    "text",
    ["Hi <Name>,", "Dear [Company] team", "Hello {{ first_name }}"],
)
def test_unfilled_placeholders_are_errors(text):
    report = lint(text, EMAIL_STARTUP, load_rules(DEFAULT_RULES_PATH))
    assert "unfilled-placeholder" in ids(report)
    assert not report.ok


def test_raw_url_warns_but_markdown_link_does_not():
    rules = load_rules(DEFAULT_RULES_PATH)
    assert "raw-url-in-email" in ids(lint("see https://example.com", EMAIL_STARTUP, rules))
    assert "raw-url-in-email" not in ids(lint("see my [portfolio](https://example.com)", EMAIL_STARTUP, rules))


def test_scopes_limit_where_a_rule_applies():
    rule = Rule(id="x", pattern="foo", message="m", kinds=("resume",), audiences=("bigtech",))
    rules = RuleSet(rules=(rule,))
    assert not lint("foo", EMAIL_STARTUP, rules).findings
    assert lint("foo", RESUME_BIGTECH, rules).findings


def test_profile_rules_override_defaults_by_id():
    base = RuleSet(rules=(Rule(id="r", pattern="a", message="old"),))
    override = RuleSet(rules=(Rule(id="r", pattern="b", message="new"),))
    merged = base.merged(override)
    assert [r.message for r in merged.rules] == ["new"]


def test_findings_report_line_and_column():
    rules = RuleSet(rules=(Rule(id="r", pattern="bad", message="m"),))
    (finding,) = lint("ok\n  bad", EMAIL_STARTUP, rules).findings
    assert (finding.line, finding.column) == (2, 3)


def test_invalid_regex_is_rejected():
    with pytest.raises(ValueError):
        Rule(id="r", pattern="(unclosed", message="m")


def test_example_profile_rules(example_profile_dir):
    rules = load_ruleset(example_profile_dir)
    assert "ten-x-engineer" in ids(lint("I am a 10x engineer", EMAIL_STARTUP, rules))


# --- your own cases, from profile/lint_cases.yaml (git-ignored; skipped in CI) ----


def _cases(profile_dir, key):
    path = profile_dir / "lint_cases.yaml"
    if not path.exists():
        pytest.skip("no profile/lint_cases.yaml")
    return yaml.safe_load(path.read_text(encoding="utf-8")).get(key, [])


def _ctx(case, default_kind="resume", default_audience="bigtech"):
    return LintContext(
        kind=case.get("kind", default_kind),
        audience=case.get("audience", default_audience),
        application=case.get("application", "intern"),
    )


def test_own_banned_claims_fail(real_profile_dir, real_rules):
    for case in _cases(real_profile_dir, "must_fail"):
        report = lint(case["text"], _ctx(case), real_rules)
        assert case["rule"] in {f.rule_id for f in report.errors}, (case, report.findings)


def test_own_allowed_claims_pass(real_profile_dir, real_rules):
    for case in _cases(real_profile_dir, "must_pass"):
        assert lint(case["text"], _ctx(case), real_rules).ok, case
