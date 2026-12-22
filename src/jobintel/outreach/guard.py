"""Checks every draft must pass before it can be stored as lint_ok.

1. The truth lint (banned claims, scoped by kind/audience/application).
2. Fact keys: every key the writer cites exists and is usable for this audience.
3. Numbers: every number in the email appears in an allowed fact, the listing, the
   style guide or the signature. This catches invented metrics that no regex list can.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from jobintel.lint import LintContext, RuleSet, lint
from jobintel.outreach.prompt import DraftRequest

_NUMBER = re.compile(r"(?<![\w.])(\d+(?:[.,]\d+)*)(?:\s*%|\s*[x×])?")


@dataclass(frozen=True)
class GuardReport:
    ok: bool
    problems: tuple[str, ...]
    lint_findings: tuple[dict, ...]


def _numbers(text: str) -> set[str]:
    return {m.group(1).replace(",", "") for m in _NUMBER.finditer(text)}


def check_draft(
    req: DraftRequest, subject: str, body: str, fact_keys: list[str], rules: RuleSet, extra_text: str = ""
) -> GuardReport:
    problems: list[str] = []
    report = lint(
        f"{subject}\n\n{body}",
        LintContext(kind="email", audience=req.audience, application=req.application),  # type: ignore[arg-type]
        rules,
    )
    problems += [f"lint [{f.rule_id}] '{f.match}': {f.message}" for f in report.errors]

    allowed = {f.key: f for f in req.facts}
    for key in fact_keys:
        if key not in allowed:
            problems.append(f"fact '{key}' is not allowed for this audience or does not exist")

    backed = _numbers(" ".join(f.text for f in req.facts))
    backed |= _numbers(req.job_text) | _numbers(req.writing_guide) | _numbers(extra_text)
    backed |= _numbers(req.title) | _numbers(req.pay_text or "") | _numbers(req.company)
    for number in sorted(_numbers(f"{subject}\n{body}") - backed):
        problems.append(f"number '{number}' is not backed by any fact or the listing")

    return GuardReport(
        ok=not problems, problems=tuple(problems), lint_findings=tuple(f.to_dict() for f in report.findings)
    )
