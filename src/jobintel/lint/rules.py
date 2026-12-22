"""Lint rule model and loading.

Rules come from two files that are merged:
- `default_rules.yaml` in this package: generic writing rules anyone can use.
- `rules.yaml` in the profile folder: claims this candidate must never make.
"""

from __future__ import annotations

import re
from functools import cached_property
from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, ConfigDict, Field, field_validator

Kind = Literal["email", "resume", "form", "dm", "cover_letter"]
Audience = Literal["startup", "bigtech", "hr", "gig"]
Application = Literal["intern", "fulltime"]
Severity = Literal["error", "warning"]

ALL_KINDS: tuple[Kind, ...] = ("email", "resume", "form", "dm", "cover_letter")
ALL_AUDIENCES: tuple[Audience, ...] = ("startup", "bigtech", "hr", "gig")
ALL_APPLICATIONS: tuple[Application, ...] = ("intern", "fulltime")

DEFAULT_RULES_PATH = Path(__file__).with_name("default_rules.yaml")


class Rule(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_.-]*$")
    pattern: str
    message: str
    severity: Severity = "error"
    case_sensitive: bool = False
    kinds: tuple[Kind, ...] = ALL_KINDS
    audiences: tuple[Audience, ...] = ALL_AUDIENCES
    applications: tuple[Application, ...] = ALL_APPLICATIONS
    suggestion: str | None = None

    @field_validator("pattern")
    @classmethod
    def _compiles(cls, v: str) -> str:
        try:
            re.compile(v)
        except re.error as exc:
            raise ValueError(f"invalid regex {v!r}: {exc}") from exc
        return v

    @cached_property
    def regex(self) -> re.Pattern[str]:
        return re.compile(self.pattern, 0 if self.case_sensitive else re.IGNORECASE)

    def applies(self, kind: Kind, audience: Audience, application: Application) -> bool:
        return kind in self.kinds and audience in self.audiences and application in self.applications


class RuleSet(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    version: int = 1
    rules: tuple[Rule, ...] = ()

    @field_validator("rules")
    @classmethod
    def _unique_ids(cls, rules: tuple[Rule, ...]) -> tuple[Rule, ...]:
        ids = [r.id for r in rules]
        dupes = sorted({i for i in ids if ids.count(i) > 1})
        if dupes:
            raise ValueError(f"duplicate rule ids: {dupes}")
        return rules

    def merged(self, other: RuleSet) -> RuleSet:
        """Rules in `other` override rules here with the same id."""
        by_id = {r.id: r for r in self.rules}
        by_id.update({r.id: r for r in other.rules})
        return RuleSet(version=max(self.version, other.version), rules=tuple(by_id.values()))


def load_rules(path: Path) -> RuleSet:
    with Path(path).open(encoding="utf-8") as fh:
        data = yaml.safe_load(fh) or {}
    return RuleSet.model_validate(data)


def load_ruleset(profile_dir: Path | None) -> RuleSet:
    rules = load_rules(DEFAULT_RULES_PATH)
    if profile_dir is not None:
        profile_rules = Path(profile_dir) / "rules.yaml"
        if profile_rules.exists():
            rules = rules.merged(load_rules(profile_rules))
    return rules
