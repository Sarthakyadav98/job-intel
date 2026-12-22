from __future__ import annotations

from pathlib import Path

import pytest

from jobintel.config import Settings
from jobintel.lint import load_ruleset

ROOT = Path(__file__).resolve().parents[1]
EXAMPLE_PROFILE = ROOT / "examples" / "profile"
REAL_PROFILE = ROOT / "profile"


@pytest.fixture
def example_profile_dir() -> Path:
    return EXAMPLE_PROFILE


@pytest.fixture
def real_profile_dir() -> Path:
    """The candidate's own profile. Git-ignored, so CI skips tests that need it."""
    if not (REAL_PROFILE / "facts.yaml").exists():
        pytest.skip("no personal profile/ folder (expected in CI)")
    return REAL_PROFILE


@pytest.fixture
def real_rules(real_profile_dir: Path):
    return load_ruleset(real_profile_dir)


@pytest.fixture
def tmp_settings(tmp_path: Path) -> Settings:
    return Settings.from_env(
        {"JOBINTEL_DATA_DIR": str(tmp_path / "data"), "JOBINTEL_PROFILE_DIR": str(EXAMPLE_PROFILE)}
    )
