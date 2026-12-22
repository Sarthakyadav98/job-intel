# Decisions

Lightweight ADRs. Newest first. A decision changes only by adding a new entry that supersedes it.

## 2026-12-10: Phase 2 (email engine)

| # | Decision | Why |
| --- | --- | --- |
| D36 | Contact order: published in the listing (HN) > published on the company's own site > pattern guess (tiers A/B, verified, approved one by one; not built yet) | Published addresses are the honest, highest-reply option |
| D37 | Company site found from links in the listing first; guessed domains (.com/.ai/.io/.co/.dev) only accepted if the page title names the company | Avoids emailing a different company that owns the name |
| D38 | Site exploration reads at most 5 pages per company, at most weekly, only for the best passing jobs | Polite, bounded, and focused on jobs you would actually email |
| D39 | The company's ATS board (Greenhouse, Lever, Ashby) found on its site is matched by title: listed = verified, board read but job absent = suspect | Fixes the "1 in 358 confirmed live" gap from Phase 1 |
| D40 | Drafts are written by the Claude API (Sonnet 5.5) through a forced tool call returning subject, body and fact keys; `manual` engine prints the same prompt for Claude Code / chat | Structured output; a free path for when there is no API key |
| D41 | The writer sees only facts usable for the audience plus sections 10–12 of source.md (stories, style guide, templates) | Same source of truth for tone as for facts |
| D42 | Three guards on every draft: truth lint, fact keys must be allowed, every number must appear in a fact/the listing/the style guide; one automatic retry with the findings | Catches invented metrics that a banned-phrase list cannot |
| D43 | Push to Gmail is a separate, explicit step (`drafts approve`), refuses drafts that failed a guard, and respects the 15-a-day cap; the signature is added by code | Human in the loop; deterministic signature and links |
| D44 | Sent/replied detection by reading the thread (gmail.readonly); follow-up due after 5 working days, once | Measures replies without a send scope |
| D45 | OAuth login runs inside the container on a port published only to 127.0.0.1 (`--service-ports`) | No Python install on the host; nothing exposed to the network |

## 2026-12-09: tuning after the first live run

| # | Decision | Why |
| --- | --- | --- |
| D26 | Support / customer-success / implementation titles are their own role type, not targeted by default | A "Technical Customer Support Engineer" reached the top 5 |
| D27 | Staffing and outsourcing signals cost 15 fit points (shown as a reason); `avoid_companies` is a hard gate | An offshore staffing firm ranked #3 only because pay was unstated |
| D28 | "engineering" counts as an engineering title ("AI-focused engineering roles") | A relevant AI listing was rejected as role type 'other' |
| D29 | Long country lists are shown as "N countries incl. India"; titles have whitespace collapsed | Readability |
| D30 | Classification fields are refreshed when a job is seen again | Rule fixes apply to stored jobs on the next fetch |
| D32 | India-only or INR-paid roles route to tier B and are judged against Indian floors; tier A stays global remote in USD | An India-only contract paid in rupees was wrongly rejected against the USD hourly floor |
| D33 | Pay floor by employment type: internships use the monthly floor, full-time the yearly one, contracts the most lenient | A monthly stipend and a yearly salary are different bars |
| D34 | Shortlists show one job per company | One active thread per company; recruiters posted near-duplicate roles |
| D35 | AI-training gigs are their own role type (not targeted) and Himalayas is queried with `ai_training=hide`; company names like "Careers", "Talent", "Recruiting" count as agency signals | Gigs are side income per the profile; agencies crowded the list |
| D31 | Exchange rates added for EUR, GBP, CAD, AUD; INR updated to ~92.9 (early Dec 2026) | AUD pay was being treated as unknown |

## 2026-12-09: Phase 1 (tier A leads)

| # | Decision | Why |
| --- | --- | --- |
| D16 | Connectors split into a pure `parse()` and a thin `fetch()`; tests use fixtures shaped like each documented API and an httpx MockTransport | Deterministic, offline tests; the network is the only untested edge |
| D17 | One shared polite HTTP client: identifying User-Agent (contact only if `JOBINTEL_CONTACT` is set), timeouts, Retry-After on 429/503, two retries max | Respect sources; a failing source is reported, not hammered |
| D18 | Per-source minimum interval (Remotive 8 h, Himalayas and Remote OK 6 h, HN 12 h), `--force` to override | Remotive asks for at most ~4 calls a day; boards update slowly anyway |
| D19 | Dedupe: company by normalised name key (suffixes like Inc./Labs dropped); opportunity by company + normalised title | Remote boards rarely give a domain; title keys drop "(Remote)" noise |
| D20 | Verification: company ATS (Greenhouse, Lever, Ashby) > source status (Himalayas) > age/repost heuristics; only the top 40 passing jobs are checked per run | Strongest evidence first; bounded number of outbound calls |
| D21 | Gates are hard (senior titles, >3 years asked, not open to India, closed, stated pay under the tier floor, untargeted role type); everything else is a visible weighted score | A near-miss list with reasons beats silent filtering |
| D22 | Unknown India eligibility and unknown pay are scored down, never rejected | Many good listings omit both; the email can ask |
| D23 | In-process daily scheduler (`jobintel schedule`) instead of cron in the image | One less moving part; testable; same code on laptop and VM |
| D24 | Pre-release reset of migration 0001 (old copy in `archive/migrations-pre-release/`) | Nothing was deployed; from now on migrations are append-only |
| D25 | Every Phase 1 source routes to tier A; tiers B and C come with their own sources in Phase 4 | All Phase 1 sources are remote boards |

## 2026-12-09: v3 restart

| # | Decision | Why |
| --- | --- | --- |
| D1 | Rebuild from scratch; v0.1 starter moved to `archive/v0.1/` | v0.1 had docs and stubs but no working code; v3 changes the core (email-first, truth lint) |
| D2 | Email-first, three tiers in order: A global remote, B Indian startups, C big tech | Founders reply to cold email far more than portals answer applications (evidence in the architecture doc) |
| D3 | Never send: Gmail `drafts.create` + `gmail.readonly` only, own OAuth app in testing mode | User stays the sender; restricted scopes are fine for a personal testing-mode app |
| D4 | Deterministic truth lint (regex rules with scopes), not an LLM judge | Must be predictable, testable and impossible to argue past |
| D5 | `source.md` stays the human source of truth; `facts.yaml` is hand-compiled and drift-checked word for word | Parsing free-form markdown automatically is brittle; a word-for-word check keeps the two honest |
| D6 | SQLAlchemy 2.0 Core + Alembic; SQLite (WAL) by default, PostgreSQL via `DATABASE_URL` | Zero-ops for one user; portable to a hosted product without a rewrite; migrations from day one |
| D7 | `tenant_id` on every table | Multi-user later without schema surgery |
| D8 | Docker Compose everywhere; one Linux VM in production; non-root image; personal data only in mounted volumes | Same artefact on laptop and VM; open-source friendly |
| D9 | uv + `uv.lock`, ruff, pytest, GitHub Actions (tests + Docker build + smoke test) | Reproducible builds; fast feedback |
| D10 | Resumes: 4 masters (+ optional Founder's Office) with rule-bound tailoring; keep Jake-style LaTeX, compiled in Docker | High fit, low risk of invented claims, familiar look |
| D11 | Guessed (pattern) emails allowed for tiers A and B only, verified and approved one by one | Founders are reachable; big-tech recruiters prefer referrals and portals |
| D12 | Tier A pay: hard cut when stated, ranking signal when not | Many good remote listings don't publish pay |
| D13 | Quotas: 5 / 5 / 3–5 per day for A / B / C, 15 emails a day max | Safe Gmail volume; quality over volume |
| D14 | X and Reddit: manual paste-a-link for now; X API budget later as its own connector | Reddit closed new free API access; X is pay-per-read |
| D15 | Settings from environment variables only | Same image, different environments |

## Open

- License for the open-source release (MIT / Apache-2.0 / AGPL-3.0). Decide before the repo goes public.
