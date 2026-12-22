"""Load the profile folder and check the fact bank against the markdown source."""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

import yaml

from jobintel.profile.models import FactBank, Preferences

SOURCE_FILE = "source.md"
FACTS_FILE = "facts.yaml"
RULES_FILE = "rules.yaml"
PREFERENCES_FILE = "preferences.yaml"

_FRONTMATTER_VERSION = re.compile(r"^version:\s*['\"]?([^'\"\n]+)['\"]?\s*$", re.MULTILINE)


class ProfileError(Exception):
    pass


@dataclass(frozen=True)
class Profile:
    directory: Path
    source_text: str
    source_version: str | None
    facts: FactBank
    preferences: Preferences


def _read_yaml(path: Path) -> object:
    if not path.exists():
        raise ProfileError(f"missing {path.name} in {path.parent}")
    with path.open(encoding="utf-8") as fh:
        return yaml.safe_load(fh)


def source_version(source_text: str) -> str | None:
    if not source_text.startswith("---"):
        return None
    end = source_text.find("\n---", 3)
    if end == -1:
        return None
    match = _FRONTMATTER_VERSION.search(source_text[3:end])
    return match.group(1).strip() if match else None


def load_profile(directory: Path) -> Profile:
    directory = Path(directory)
    if not directory.is_dir():
        raise ProfileError(f"profile folder not found: {directory}")
    source_path = directory / SOURCE_FILE
    if not source_path.exists():
        raise ProfileError(f"missing {SOURCE_FILE} in {directory}")
    source_text = source_path.read_text(encoding="utf-8")
    try:
        facts = FactBank.model_validate(_read_yaml(directory / FACTS_FILE))
        preferences = Preferences.model_validate(_read_yaml(directory / PREFERENCES_FILE))
    except ValueError as exc:  # pydantic.ValidationError subclasses ValueError
        raise ProfileError(str(exc)) from exc
    return Profile(
        directory=directory,
        source_text=source_text,
        source_version=source_version(source_text),
        facts=facts,
        preferences=preferences,
    )


def normalise(text: str) -> str:
    """Strip markdown emphasis and code marks, unify quotes and collapse whitespace."""
    text = re.sub(r"[*`]", "", text)
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    return re.sub(r"\s+", " ", text).strip().lower()


def check_drift(profile: Profile) -> list[str]:
    """Problems that mean facts.yaml no longer matches source.md."""
    problems: list[str] = []
    if profile.source_version is None:
        problems.append("source.md has no 'version:' in its front matter")
    elif profile.source_version != profile.facts.profile_version:
        problems.append(
            f"facts.yaml is for profile version {profile.facts.profile_version}, "
            f"but source.md is version {profile.source_version}"
        )
    haystack = normalise(profile.source_text)
    for fact in profile.facts.facts:
        if fact.verbatim and normalise(fact.text) not in haystack:
            problems.append(f"fact '{fact.key}' is not in source.md word for word")
    return problems
