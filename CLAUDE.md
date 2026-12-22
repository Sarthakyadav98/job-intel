# CLAUDE.md: rules for coding sessions on Job Intel

Read `docs/ARCHITECTURE.md`, `docs/DECISIONS.md` and `docs/ROADMAP.md` before changing code.
Work one roadmap phase at a time and finish its "done when" check before starting the next.

## Product promises (never break these)

1. **Never send.** Gmail access is `drafts.create` (gmail.compose) and `gmail.readonly` only.
   No `messages.send`, no SMTP, no broader scopes. `tests/test_safety.py` enforces this.
2. **Never invent.** Generated text may only use facts from `profile/facts.yaml`, and every
   draft must pass `jobintel.lint` before it is stored as lint_ok. Never weaken a lint rule to
   make a draft pass; fix the draft or ask the user.
3. **Personal data stays out of git and images.** `profile/`, `data/`, `.env` are ignored by
   git and Docker. Tests that need the real profile use the `real_profile_dir` fixture, which
   skips in CI.
4. **Respect source terms.** Official APIs and feeds only. No scraping of LinkedIn, Wellfound,
   Naukri, YC or Reddit; those come in through the paste-a-link inbox.

## Engineering conventions

- Python 3.12, uv for dependencies (`uv add`, commit `uv.lock`), ruff for lint and format.
- Pure functions in the core; I/O at the edges (connectors, Gmail, DB). Pydantic models for
  anything crossing a boundary.
- SQLAlchemy Core (not ORM). Schema lives in `src/jobintel/db/schema.py`; after changing it run
  `uv run jobintel db revision -m "what changed"` and commit the migration.
  `tests/test_db.py::test_migrations_match_schema` fails if you forget.
- Every table has `tenant_id`. Always filter by it, even though there is one user today.
- Settings come from environment variables only (`jobintel.config.Settings`).
- Tests first for anything that decides what reaches a human: verify, score, lint, contact
  finding. Use fixtures in `tests/fixtures/`, never live network calls in tests.
- Keep the Docker image working: `docker compose build && docker compose run --rm jobintel doctor`.

## Profile edits

`profile/source.md` is the source of truth and is edited by the user. If a fact changes:
edit `source.md`, bump its `version`, update `facts.yaml` (and `profile_version`), then run
`uv run jobintel profile check`. Never edit `facts.yaml` wording so it no longer matches.
