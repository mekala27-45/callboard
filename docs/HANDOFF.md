# If I am out tomorrow

Everything a person needs to keep Callboard running without asking me. It was tested by a reader who had only this page and a fresh clone. What that reader ran into is at the end.

## What runs, and where

| What | Where | Notes |
| --- | --- | --- |
| The service | Render, one web service named `callboard`, 0.5 CPU and 512 MB, Virginia | One container with three processes: web, worker with scheduler, and the emitter of the simulated vendors |
| The database | Supabase, free plan, reached through the session pooler | Two schemas. `app` is the console. `upstream` is the vendor side |
| The checks | GitHub Actions, workflow `ci` | Five jobs on every pull request and on main |
| The outside monitor | GitHub Actions, workflow `monitor` | Smoke test against the live address every 15 minutes |
| The statement job | GitHub Actions, workflow `statement` | A browser downloads the statement from the portal every morning |
| The backup | GitHub Actions, workflow `backup` | Every night, encrypted, kept 14 days |
| The restore check | GitHub Actions, workflow `restore` | Every week, into a database on the runner |
| The long property test | GitHub Actions, workflow `nightly` | The one rule under 2000 random fault schedules |

Live address: <https://callboard-8m5k.onrender.com>. `/status` says which commit is live.

## Who owns what

Every schedule, alert rule and integration has an owner and a backup. They are rows in the database, and the Systems page shows them. In the demo agency the operations manager owns the integrations and most alerts, the admin is the backup, and finance owns the sheet. Outside the demo that is one person and one backup. Write both names here when that changes.

## Every day

1. Open **Today**. Alerts are at the top. An open alert has a runbook. Follow it.
2. Open **Systems**. Every integration should say OK, or say what it waits for.
3. GitHub, the Issues tab: an open issue labeled `incident` means the outside monitor failed. `docs/runbooks/host-down.md` is the first page to read.

## Every week

1. **Drills** page: the newest record of the drill named Restore the database should be less than eight days old and should not say did not pass.
2. **Reports** page: the reliability table, and what the model cost.
3. GitHub, Actions tab: the workflows `monitor`, `statement`, `backup` and `nightly` have run on their schedules. On 28 November 2026 no scheduled workflow had fired on this repository yet, and the monitor was started by hand. If a schedule has not fired for a day, start the workflow by hand and switch it off and on again on its Actions page.

## Where each secret lives

Names only. Values are in the host settings, the repository secrets and one password manager, and nowhere else.

| Name | Host settings | Repository secrets | What it is |
| --- | --- | --- | --- |
| `DATABASE_URL` | yes | | The session pooler address of the database, with its password |
| `SECRET_KEY` | yes, made by the host | | Signs sessions and seals stored vendor credentials |
| `WEBHOOK_SECRET` | yes, made by the host | | Signs deliveries from the simulated vendors |
| `MACHINE_TOKEN` | yes, made by the host | yes, the same value | The monitor, the statement job and the restore check |
| `ANTHROPIC_API_KEY` | yes | | The model. Any value that is not a key means the rules write every note |
| `BACKUP_DATABASE_URL` | | yes | The same address as `DATABASE_URL` |
| `BACKUP_PASSPHRASE` | | yes | Encrypts the nightly backup. Without it a backup cannot be read |

`docs/runbooks/leaked-secret.md` says how to replace each one.

## Run it on your own machine

You need Python 3.12 or newer with `uv`, Node 22 with `pnpm`, and a Postgres 16 in which you can create a database. Docker is not needed.

```
git clone https://github.com/mekala27-45/callboard && cd callboard
createdb callboard_dev
cp .env.example .env
```

Open `.env`. Put the address of the new database into `DATABASE_URL`, and a random value into each of `SECRET_KEY`, `WEBHOOK_SECRET` and `MACHINE_TOKEN`. `openssl rand -hex 32` makes one. Leave `DEMO_MODE=1`. Then:

```
uv sync
pnpm --dir ui install
pnpm --dir ui build
uv run --env-file .env python -m callboard.supervisor
```

The first start builds the schema, seeds the demo agency and begins to load ninety days of history through the connectors. That takes about eight minutes. The console is usable from the first minute. Figures say not verified until their data is in.

Open <http://127.0.0.1:8000> and sign in with one press as any demo role. To use another port, add `PORT=8010` to `.env`.

## Clear an alert

An alert resolves itself when its condition clears. To see one open and clear:

1. Sign in as **Avery Lindholm**, the admin. Open **Drills** and press **Start the fault** on the first drill, A vendor refuses our token.
2. Open **Systems**. Find the schedule `posts.youtube` and press **Run now**. Within a few seconds the integration YouTube says Needs reconnect.
3. Open **Alerts**. Within a minute there is an alert, with an owner, a backup, a link to its runbook and a first note.
4. Open **Chaos** and press **Clear now** on the active fault. Then open **Systems** and press **Reconnect** on YouTube.
5. Open **Alerts** again. Within a minute the alert is gone from the open list. Nobody closed it.

## Release

1. Work on a branch. Before a commit: `uv run ruff check . && uv run mypy && uv run python scripts/check_boundaries.py`, and the tests named in the README.
2. Open a pull request. The template asks what, why, risk, test evidence and rollback.
3. Merge when all five checks are green. Render deploys main after the checks on the merge commit have passed. The new container migrates under a lock before it takes traffic.
4. Check `/status` for the new commit, then run `python3 scripts/smoke.py --base-url https://callboard-8m5k.onrender.com --expect-commit <sha>`.

A migration only adds. The release before it has to keep working on the new schema, because for a moment both run.

## Roll back

Revert the merge through a pull request and merge it. `docs/runbooks/bad-deploy.md` has the steps, and `docs/drills/` has the record of doing it, with the minutes it took.

## Restore

`docs/runbooks/database-lost.md`. The backup is the artifact of the newest good run of the workflow `backup`. `scripts/restore_check.sh` restores it and says whether every table matches.

## Where to read more

| For | Read |
| --- | --- |
| What every setting does | `docs/environments.md` |
| What to do for an alert | `docs/runbooks/`, one page per alert rule and five more |
| Why something is built the way it is | `docs/decisions/` |
| What went wrong so far | `docs/incidents/` |
| What is not built | the end of `README.md` |
| Rules for AI coding tools in this repository | `AGENTS.md` |
