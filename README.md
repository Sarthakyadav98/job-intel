# Job Intel

Finds verified job opportunities, finds a real person to email, and drafts a specific,
honest email and resume from one source-of-truth profile. **It never sends anything:**
every email lands in Gmail drafts and a human sends it.

Status: **v0.3, Phase 2** (email engine: contacts, guarded drafts, Gmail drafts). Setup: [docs/GMAIL_SETUP.md](docs/GMAIL_SETUP.md). See [docs/ROADMAP.md](docs/ROADMAP.md).

## Why

Job portals are flooded and full of ghost listings, while a short, specific email to a
founder still gets read. Job Intel puts effort where a human reads it, and refuses to let
an AI inflate your claims: a deterministic *truth lint* blocks any draft that says something
your profile doesn't back.

## Quick start (Docker)

```bash
cp -r examples/profile profile        # then replace it with your own facts
docker compose build
docker compose run --rm jobintel doctor
docker compose run --rm jobintel profile check
echo "I led a team for 13 months" | docker compose run --rm -T jobintel lint - --kind resume --audience bigtech
docker compose run --rm jobintel run                    # fetch, verify, score, print today's shortlist
docker compose run --rm jobintel shortlist --near-misses
docker compose up -d scheduler                          # daily run at 07:40 IST
```

## Quick start (uv, no Docker)

```bash
uv sync
uv run jobintel doctor
uv run pytest
```

## The profile folder

`profile/` is git-ignored and never baked into images. It holds four files:

| File | What it is |
| --- | --- |
| `source.md` | The human-edited source of truth. Every claim has a confidence label. |
| `facts.yaml` | The fact bank generators may use. `jobintel profile check` fails if it drifts from `source.md`. |
| `rules.yaml` | Claims this candidate must never make (regex rules with scopes). |
| `preferences.yaml` | Tiers, pay floors and daily quotas. |

`examples/profile/` is a fictional candidate you can run against.

## Documentation

- [Architecture](docs/ARCHITECTURE.md)
- [Decisions](docs/DECISIONS.md)
- [Roadmap](docs/ROADMAP.md)
- [Deployment](docs/DEPLOYMENT.md)
