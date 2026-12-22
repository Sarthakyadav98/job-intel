# Architecture (v3)

This file is the short version of the design that lives with the code.

## Shape

```
 Source connectors ─┐
 Paste-a-link inbox ┼─► Ingest/dedupe ─► Verify ─► Score/route (A,B,C)
 Profile source ────┘                                   │
                     Find contact ◄─────────────────────┘
                          │
                          ▼
                        Draft ─► Truth lint ─► Gmail drafts (human sends)
                                                    │
                     SQLite tracker ◄── replies ─────┘ ─► Weekly review
          MCP server: Claude Code / desktop / claude.ai read and act on the same data
```

## Priority tiers

| Tier | What | Pay bar | Channel |
| --- | --- | --- | --- |
| A | Global remote, open to your country | tier floors in `preferences.yaml` (hard cut when pay is stated) | Founder / hiring-manager email |
| B | Local startups and local-pay roles | tier floors in `preferences.yaml`, by internship or full-time | Founder email |
| C | Big tech and product companies | tier floors; unknown pay is fine | Official board + referral ask |

## Layers

| Layer | Package | Notes |
| --- | --- | --- |
| Config | `jobintel.config` | Environment variables only |
| Storage | `jobintel.db` | SQLAlchemy Core schema, Alembic migrations shipped in the package |
| Profile | `jobintel.profile` | Loads `source.md`, `facts.yaml`, `preferences.yaml`; drift check |
| Truth lint | `jobintel.lint` | Deterministic regex rules with kind / audience / application scopes |
| Connectors | `jobintel.sources` | Himalayas, Remotive, Remote OK, HN Who is hiring; pure `parse()` + polite `fetch()` |
| Pipeline | `jobintel.pipeline` | classify, store/dedupe, verify, score, run, shortlist (contact + draft in Phase 2) |
| Resumes | `jobintel.resume` | Phase 3: masters + rule-bound tailoring, Jake-style LaTeX |
| Interfaces | `jobintel.cli`, `jobintel.mcp`, `jobintel.dashboard` | CLI now; MCP and Streamlit in Phase 5 |

## Data model

`source_run`, `raw_posting`, `company`, `opportunity`, `contact`, `resume_variant`, `draft`,
`thread`, `event`. Every table has `id`, `tenant_id`, `created_at`, `updated_at`. See
`src/jobintel/db/schema.py`.

## Truth lint

Rules come from `src/jobintel/lint/default_rules.yaml` (generic) merged with
`profile/rules.yaml` (candidate-specific, overrides by id). Each rule can be scoped to:

- `kinds`: email, resume, form, dm, cover_letter
- `audiences`: startup, bigtech, hr, gig
- `applications`: intern, fulltime

Profile confidence labels map onto this: `[CHECK]` facts get rules scoped to non-startup
audiences, `[HOLD]` facts get rules everywhere they must not appear.

## Daily run (Phase 1)

1. Each enabled source is fetched unless it ran successfully within its minimum interval.
2. Postings are stored: raw payload, company (by name key), opportunity (by company + title
   key), and any contact address published in the post.
3. Every new opportunity is classified (role type, seniority, years asked, India eligibility,
   pay in USD/h) and scored.
4. The 40 best passing jobs are verified against the company's ATS or the source, then
   rescored.
5. The shortlist is the top N passing, non-dead tier A jobs (N = the tier's daily quota).
   `--near-misses` shows the best jobs that failed a gate, with the reason.

Attribution: every shortlisted job links to the listing on its source (Himalayas, Remotive and
Remote OK require this), and nothing is redistributed.
