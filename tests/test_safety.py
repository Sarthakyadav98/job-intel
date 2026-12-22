"""Guards for the two promises the product makes: never send, never invent."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src"

FORBIDDEN = [
    (re.compile(r"messages\(\)\s*\.\s*send\("), "Gmail messages.send"),
    (re.compile(r"gmail\.send"), "the gmail.send scope"),
    (
        re.compile(r"auth/gmail\.modify|/auth/mail\.google\.com"),
        "a Gmail scope broader than compose/readonly",
    ),
    (re.compile(r"smtplib"), "direct SMTP"),
]


def test_no_code_path_can_send_email():
    offenders = []
    for path in SRC.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        offenders += [f"{path.relative_to(SRC)}: {what}" for rx, what in FORBIDDEN if rx.search(text)]
    assert offenders == []


# ---------------------------------------------------------------- nothing private in the repo

ROOT = Path(__file__).resolve().parents[1]
SKIP_SCAN = {"uv.lock", "tests/test_safety.py"}

SECRET_PATTERNS = [
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),  # Anthropic API key
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"\bya29\.[A-Za-z0-9_-]{20,}"),  # Google access token
    re.compile(r"\"refresh_token\"\s*:\s*\"[^\"]+\""),
    re.compile(r"\"client_secret\"\s*:\s*\"[^\"]+\""),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}\b"),
]


def tracked_files() -> list[Path]:
    """Files git would publish; falls back to a walk that skips ignored folders."""
    import subprocess

    try:
        out = subprocess.run(
            ["git", "-c", "safe.directory=*", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout.split()
        if out:
            return [ROOT / f for f in out]
    except (OSError, subprocess.CalledProcessError):
        pass
    ignored = {".git", "profile", "data", "archive", ".venv", "__pycache__", ".ruff_cache", ".pytest_cache"}
    return [p for p in ROOT.rglob("*") if p.is_file() and not ignored & set(p.relative_to(ROOT).parts)]


def _texts():
    for path in tracked_files():
        rel = path.relative_to(ROOT).as_posix()
        if rel in SKIP_SCAN or not path.exists():
            continue
        try:
            yield rel, path.read_text(encoding="utf-8")
        except (UnicodeDecodeError, OSError):
            continue


def test_no_secrets_in_tracked_files():
    hits = [f"{rel}: {rx.pattern}" for rel, text in _texts() for rx in SECRET_PATTERNS if rx.search(text)]
    assert hits == []


def test_no_private_terms_in_tracked_files():
    """Terms listed in profile/private_terms.txt (git-ignored) must never be committed."""
    terms_file = ROOT / "profile" / "private_terms.txt"
    if not terms_file.exists():
        import pytest

        pytest.skip("no profile/private_terms.txt (expected in CI)")
    terms = [
        t.strip().lower()
        for t in terms_file.read_text(encoding="utf-8").splitlines()
        if t.strip() and not t.startswith("#")
    ]
    hits = [f"{rel}: '{t}'" for rel, text in _texts() for t in terms if t in text.lower()]
    assert hits == []
