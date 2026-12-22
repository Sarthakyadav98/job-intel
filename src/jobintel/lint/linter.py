"""The truth lint: every generated email, resume or form answer passes through here.

It is deliberately dumb and deterministic: regex rules with scopes. A model can
write the draft; it cannot talk its way past this check.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from jobintel.lint.rules import Application, Audience, Kind, RuleSet, Severity


@dataclass(frozen=True)
class LintContext:
    kind: Kind
    audience: Audience
    application: Application = "intern"


@dataclass(frozen=True)
class Finding:
    rule_id: str
    severity: Severity
    message: str
    match: str
    line: int
    column: int
    suggestion: str | None = None

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class LintReport:
    findings: tuple[Finding, ...]

    @property
    def errors(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == "error")

    @property
    def warnings(self) -> tuple[Finding, ...]:
        return tuple(f for f in self.findings if f.severity == "warning")

    @property
    def ok(self) -> bool:
        return not self.errors


def _position(text: str, index: int) -> tuple[int, int]:
    line = text.count("\n", 0, index) + 1
    column = index - (text.rfind("\n", 0, index) + 1) + 1
    return line, column


def lint(text: str, ctx: LintContext, rules: RuleSet) -> LintReport:
    findings: list[Finding] = []
    for rule in rules.rules:
        if not rule.applies(ctx.kind, ctx.audience, ctx.application):
            continue
        for m in rule.regex.finditer(text):
            line, column = _position(text, m.start())
            findings.append(
                Finding(
                    rule_id=rule.id,
                    severity=rule.severity,
                    message=rule.message,
                    match=m.group(0),
                    line=line,
                    column=column,
                    suggestion=rule.suggestion,
                )
            )
    findings.sort(key=lambda f: (f.line, f.column, f.rule_id))
    return LintReport(findings=tuple(findings))
