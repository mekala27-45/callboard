# If I am out tomorrow

Everything a person needs to keep Callboard running without asking me. The page was tested by a reader who had only this page and a fresh clone. What that reader ran into is at the end, and the page has been changed for every point.

## What runs, and where

| What | Where | Notes |
| --- | --- | --- |
| The service | Render, one web service named `callboard`, 0.5 CPU and 512 MB, Virginia | One container with three processes: web, worker with scheduler, and the emitter of the simulated vendors |
| The database | Supabase, free plan, Postgres 17, reached through the session pooler | Two schemas. `app` is the console. `upstream` is the vendor side |
| The checks | GitHub Actions, workflow `ci` | Five jobs on every pull request and on main |
| The outside monitor | GitHub Actions, workflow `monitor` | Smoke test against the live address every 15 minutes |
| The statement job | GitHub Actions, workflow `statement` | A browser downloads the statement from the portal every morning |
| The backup | GitHub Actions, workflow `backup` | Every night, encrypted, kept 14 days |
| The restore check | GitHub Actions, workflow `restore` | Every week, into a database on the runner |
| The long property test | GitHub Actions, workflow `nightly` | The one rule under 2000 random fault schedules |

Live address: <https://callboard-8m5k.onrender.com>. `/status` says which commit is live.

## Who owns what

Every schedule, alert rule and integration has an owner and a backup. They are rows in the database, and the Systems page shows them. In the demo agency:

- The operations manager owns every integration, every schedule and eight of the thirteen alert rules. The admin is the backup.
- Finance owns the three alert rules about money and the sheet: a reconciliation break, a late statement, a sheet that differs. The operations manager is the backup.
- The admin owns two: the outside monitor and the model spend. The operations manager is the backup.

Outside the demo that is one person and one backup. Write both names here when that changes.

## Every day

1. Open **Today**. Open alerts are in a card at the top, on the right on a wide screen. Each one names its owner and links to its runbook. Follow it.
2. Open **Systems**. Every integration should say OK, or say what it waits for.
3. GitHub, the Issues tab: an open issue labeled `incident` means the outside monitor failed. `docs/runbooks/host-down.md` is the first page to read.

## Every week

1. **Drills** page: the newest record of the drill named Restore the database from a backup should be less than eight days old and should not say did not pass.
2. **Reports** page: the reliability table, and what the model cost.
3. GitHub, Actions tab: the workflows `monitor`, `statement`, `backup` and `nightly` have run on their schedules. On the first day of this repository the first scheduled run came hours late, and `docs/incidents/` has the note. If a schedule has not fired for a day, start the workflow by hand from its page. A red run of `backup` means no backup was made that night. The monitor and the statement job end green even when they fail, and say so in the console instead.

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

Saving a value in the host settings starts a deploy of the newest commit on main at once. It does not wait for the checks.

## Run it on your own machine

You need `uv`, Node 22 with `pnpm`, and a Postgres 16 or 17 in which you can create a database. `uv` fetches Python 3.13 if it is not there. Docker is not needed.

```
git clone https://github.com/mekala27-45/callboard && cd callboard
createdb callboard_dev
cp .env.example .env
```

If your Postgres wants a host, a user and a password, give them: `createdb -h HOST -U USER callboard_dev`. If a database of that name exists already, pick another name and use it below. Do not start a second service on a database that is in use.

Open `.env` and fill in four values.

- `DATABASE_URL` has the form `postgresql://USER:PASSWORD@HOST:5432/callboard_dev`, with your own user and password.
- `SECRET_KEY`, `WEBHOOK_SECRET` and `MACHINE_TOKEN` each get a random value. `openssl rand -hex 32` makes one.

Leave `HOST=127.0.0.1` and `DEMO_MODE=1` as they are. In demo mode anyone who can reach the port signs in as admin with one press, and that line keeps the port to your own machine.

If port 8000 is taken, add one line, for example `PORT=8010`. Nothing else needs to change. Then:

```
uv sync
pnpm --dir ui install
pnpm --dir ui build
uv run --env-file .env python -m callboard.supervisor
```

The command keeps the terminal and prints one line of JSON per event. The service is up when a line says `supervisor.started`. Ctrl+C stops all three processes.

Open <http://127.0.0.1:8000>, or your own port, and sign in with one press as any demo role.

The first start builds the schema, seeds the demo agency and loads ninety days of history through the connectors. That takes about nine minutes. Until it is done, Today shows a banner about planned posts whose data is too old to judge and lists them under Cannot confirm, and Portfolio says no data for link clicks. The load is done when the banner is gone and link clicks are numbers.

## Clear an alert

Do this on your own machine, after the first load is done. An alert resolves itself when its condition clears. To see one open and clear:

1. Sign in as **Avery Lindholm**, the admin. Open **Drills** and press **Start the fault** on the first drill, A vendor refuses our token. A line confirms it for a few seconds. The fault ends by itself after five minutes.
2. Open **Systems**. Find the schedule `posts.youtube` and press **Run now**. Within about 15 seconds the integration YouTube says Needs reconnect, and the schedule row says Failed. That is expected.
3. Open **Alerts**. Within a minute and a half there is an alert, with an owner, a backup, a link to its runbook and a first note. Press nothing on the alert.
4. Open **Chaos** and press **Clear now** on the active fault. If no fault is listed, it has ended by itself. Then open **Systems** and press **Reconnect** on YouTube.
5. Open **Alerts** again. Within a minute and a half the alert is gone from the open list. Under All, with the resolved ones, it says Cleared by itself. Nobody closed it.

If you want the drill on record, go back to **Drills**, fill in the minutes and what you saw, and record it.

## Release

1. Work on a branch. Before a commit:

```
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python scripts/check_boundaries.py
uv run pytest -m "not e2e and not property"
cd ui && pnpm lint && pnpm typecheck && pnpm test
```

The tests need a Postgres database of their own, named in `TEST_DATABASE_URL`. They empty the database they are given, every time. Never point them at one you want to keep.

2. Open a pull request. The template asks what, why, risk, test evidence and rollback.
3. Merge when all five checks are green. Render deploys main after the checks on the merge commit have passed. The new container migrates under a lock before it takes traffic.
4. Check `/status` for the new commit, then run `python3 scripts/smoke.py --base-url https://callboard-8m5k.onrender.com --expect-commit <sha>`.

A migration only adds. The release before it has to keep working on the new schema, because for a moment both run.

## Roll back

Revert the merge through a pull request and merge it. `docs/runbooks/bad-deploy.md` has the steps, and `docs/drills/2026-11-28-rollback.md` is the record of doing it, with the minutes it took.

## Restore

`docs/runbooks/database-lost.md`. The backup is the artifact of the newest good run of the workflow `backup`. `scripts/restore_check.sh` restores it into an empty database and ends in one of three ways: every table matches, some tables differ, or the restore was not tried. The last one means the Postgres client tools on the machine are not of the same major version as the server. The line it prints says which version is missing.

## Where to read more

| For | Read |
| --- | --- |
| What every setting does | `docs/environments.md` |
| What to do for an alert | `docs/runbooks/`, one page per alert rule and five more |
| How to read the console, for people who are not engineers | `docs/operator-guide.md` |
| Every table, column and metric | `docs/data-dictionary.md` |
| Why something is built the way it is | `docs/architecture.md` and `docs/decisions/` |
| What went wrong so far | `docs/incidents/` |
| What is not built | the end of `README.md` |
| Rules for AI coding tools in this repository | `AGENTS.md` |

## What the first reader ran into

On 28 November 2026 a reader with no other context got this page and a fresh clone, and two tasks: start the system from an empty database, and clear one alert. Both worked. The reader ran the five steps three times and reported 24 points about the page. `docs/drills/2026-11-28-handoff-page-test.md` has all of them. The ones that would have stopped or misled someone:

- `createdb` failed as written on a Postgres that wants a host, a user and a password, and the page did not show the form of the database address.
- The page did not say that the service listens on every address, with a one press sign in as admin.
- The sentence about another port stood after the start command.
- The page did not say what a good start looks like or how to stop it.
- The first load took almost nine minutes, not eight, and no sign of its end was named.
- A drill during the first load did not go as written: the load ran into the fault before the reader pressed anything.
- The times in the steps were too short. An alert can take a minute and a half to show, not a minute.
- The page did not say that the fault ends by itself. A slow reader found nothing to clear.
- The page promised this section and a rollback record. Neither existed yet.

The reader also saw three things that were wrong in the product and not on the page. All three are fixed: a run in flight was shown as failed, a resolved alert still offered Approve on its note, and a run said GiveUp: youtube is needs reconnect.
