# Deployment

One image, three places: your laptop, a VM, and (later) a hosted product.

## Laptop (Windows, Docker Desktop)

```powershell
copy .env.example .env
docker compose build
docker compose run --rm jobintel doctor
```

Data lands in `.\data\jobintel.db`; your profile is mounted read-only from `.\profile`.

## Production VM (single user)

Any small Linux VM with Docker Engine and the Compose plugin.

```bash
git clone <your repo> jobintel && cd jobintel
scp -r profile/ vm:~/jobintel/profile/     # from your laptop; never commit it
docker compose -f compose.yaml -f compose.prod.yaml build
docker compose -f compose.yaml -f compose.prod.yaml run --rm jobintel doctor
```

- Data lives in the named volume `jobintel-data` (owned by uid 10001 inside the container).
- Secrets (Gmail OAuth token, later API keys) live in `.env` and `data/secrets/` on the VM only.
- Backups: nightly `sqlite3 .backup` of the volume to another disk or bucket. Phase 1 adds a
  `backup` command and the scheduler service.
- Updates: `git pull && docker compose ... build && docker compose ... up -d`. Migrations run
  automatically on start (`JOBINTEL_AUTO_MIGRATE=1`).

## Hosted product (later)

- Set `DATABASE_URL` to PostgreSQL and install the `postgres` extra.
- One `tenant_id` per user; every query already filters by it.
- A public Gmail integration needs Google's OAuth verification and a security assessment for
  restricted scopes; the remote job boards' terms forbid redistributing their listings. Both
  must be solved before offering it to others.
