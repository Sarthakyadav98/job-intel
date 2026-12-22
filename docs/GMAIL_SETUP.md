# Connect Gmail and the Claude API (one time, about 15 minutes)

Job Intel only ever **creates drafts** in your Gmail and **reads** threads to see whether you
sent a draft and whether someone replied. It has no way to send mail.

## 1. Google Cloud OAuth client (your own, private)

1. Open https://console.cloud.google.com and create a project, e.g. `job-intel`.
2. **APIs & Services → Library →** search "Gmail API" → **Enable**.
3. **Google Auth Platform → Get started** (the OAuth consent screen):
   - App name: `Job Intel`; support email: your Gmail.
   - Audience: **External**. Contact email: your Gmail. Create.
4. **Audience → Test users → Add users →** your own Gmail address.
5. **Clients → Create client →** Application type **Desktop app**, name `job-intel` → Create →
   **Download JSON**.
6. Save the file as `data\secrets\gmail_client_secret.json` inside the `job-intel` folder
   (create the `secrets` folder if it doesn't exist). Never commit it; `data/` is git-ignored.

## 2. Log in once

```powershell
docker compose run --rm --service-ports jobintel auth gmail
```

It prints a Google URL. Open it in your browser, pick your account, and allow access.
Google will warn that the app isn't verified: that is expected, because it is your own
private app. Choose **Continue**. The browser then shows "Job Intel can now create Gmail
drafts" and the token is saved to `data\secrets\gmail_token.json`.

While the app is in **Testing**, Google expires the login after about a week. When a command
says "Gmail login expired", run the command above again.

## 3. Claude API key (writes the drafts)

1. Open https://console.anthropic.com → **API keys → Create key**.
2. Add a little credit under Billing (a draft costs around a cent with Claude Sonnet).
   A Claude.ai subscription does not include API credit.
3. Copy `.env.example` to `.env` (if you haven't) and set `ANTHROPIC_API_KEY=...`.

No key? Set `outreach.engine: manual` in `profile/preferences.yaml`. Then
`jobintel draft prompt <job id>` prints the prompt for Claude Code or a Claude chat, and
`jobintel draft add <job id> --subject "..." --file body.md` stores the answer. The same checks apply.

## 4. Daily routine

```powershell
docker compose run --rm jobintel run          # finds jobs + contacts, writes drafts
docker compose run --rm jobintel drafts       # list drafts waiting for you
docker compose run --rm jobintel drafts show 3
docker compose run --rm jobintel drafts approve 3   # puts it in Gmail drafts, resume attached
# read it once more in Gmail and press Send yourself
docker compose run --rm jobintel sync         # notices what you sent and who replied
docker compose run --rm jobintel followups    # who to nudge (once) after 5 working days
```
