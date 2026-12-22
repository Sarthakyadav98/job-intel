# Roadmap

Each phase ends with something usable that day.

| Phase | Builds | Done when | Status |
| --- | --- | --- | --- |
| 0. Foundations | Repo, Docker, CI, schema + migrations, profile loader + drift check, truth lint, CLI | Lint fails drafts with 6.5×, 13 months, 8.61, staging, "led a team" (intern), WebSocket (resume); `doctor` green in Docker | done (9 Dec 2026) |
| 1. Tier A leads | Himalayas, Remotive, RemoteOK, HN connectors; normalise, dedupe, verify, score; scheduler service; `jobintel run` shortlist | Daily shortlist of India-eligible remote roles with reasons | done |
| 2. Email engine | Published-contact finder, outreach-writer skill, Gmail drafts, quotas, follow-up dates | First tier A emails drafted by the system, sent by the user | **built, awaiting Gmail + API key setup** |
| 3. Resumes | Fact tags per master, tailoring rules, LaTeX renderer in Docker, one-page and text-extract checks | Every draft has a matching one-page PDF | |
| 4. Tiers B and C | Funding feeds, Greenhouse / Lever / Ashby boards, paste-a-link inbox, referral-ask template | All three tiers in one shortlist | |
| 5. Review and learning | MCP server, Streamlit review page, reply tracking, weekly review | Whole day runnable from a Claude chat; reply rate per tier and template | |
| 6. SaaS readiness | Auth, PostgreSQL, OAuth app verification, terms-safe sources only | Only if the personal version converts and others ask | later |

## Phase 1 status

Built: Himalayas, Remotive, Remote OK and HN connectors; normalise and dedupe (company by
name key, opportunity by company + title key); published contacts from HN posts; verification
against Greenhouse / Lever / Ashby and Himalayas' status endpoint; gates and a 0–100 score with
reasons; `jobintel run`, `jobintel shortlist [--near-misses]`, `jobintel schedule`; a `scheduler`
service in Compose. All tests run offline against fixtures shaped like each documented API.

Still to do before calling Phase 1 done: the first live run on the laptop (the build sandbox
cannot reach the job boards), then tune search terms and skills from what comes back.

## Phase 2 status

Built: site discovery (published inboxes, ATS boards, title match on the board), contact ranking,
drafting with the Claude API or a manual/Claude Code path, three guards (truth lint, allowed fact
keys, backed numbers) with one retry, `drafts approve` into Gmail with the resume attached,
sent/reply sync, follow-up dates, `mark` for jobs handled outside the app. Not built yet: pattern
guesses for founder addresses (needs a name source and a verifier).

## Phase 3 notes for the next session

- Move `build.py` (one-page Jake-style LaTeX from facts.yaml) into `jobintel.resume`; add TeX Live
  to the Docker image in its own stage.
- Tailoring rules: headline + bullet order + which projects, chosen by role family; never new text.
- Checks: one page, text extractable, truth lint on the extracted text.
