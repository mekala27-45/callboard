# Callboard

The daily operations board for a creator agency. It answers three questions an operations lead asks every morning: what is due today, what was missed, and which numbers on the page can be trusted.

The agency is made up. Kestrel Lane Creators has 22 creators, 200 accounts on five platforms, three account managers and five operators. The platforms are simulated too, so every failure can be repeated on purpose. Demo data. Fictional agency. Every handle ends in `_demo`.

![The board for today](docs/screenshots/today.png)

## Live

<https://callboard-8m5k.onrender.com>

Sign in takes one press. Each demo role sees a different console.

| Role | Sign in as | Sees |
| --- | --- | --- |
| Ops manager | Dana Whitlock | Every creator and every system. Runs jobs, reconnects integrations. |
| Account manager | Marcus Bell | Their own creators, with revenue. |
| Operator | Josie Park | The accounts they post for. No revenue. Reports trouble with an account. |
| Finance | Grace Keller | Revenue and reconciliation. No integrations. |
| Admin | Avery Lindholm | Everything, and the fault switches. |

## The one rule

A number is either verified against its controlling source, or it says that it is not. Never silently wrong.

In the product that means:

- Every figure carries its source, its period, its time zone, gross or net, the time it was pulled and its status. The service cannot build a figure without them, and the interface refuses to draw one that arrives without them.
- Revenue is verified against the daily statement of the subscription platform. Link clicks are verified against the daily count of the link service. Followers and views come from the platform itself, and a day counts once the platform has stopped adjusting it or the pull is less than 26 hours old.
- A total adds up verified cells only and says how many it leaves out. What the rest would add is offered beside it, labeled as an estimate.
- A planned post is called missed only when the posting data is fresh enough to know. Otherwise the board says cannot confirm.

![A number opened](docs/screenshots/figure.png)

The test of the rule is `tests/property/test_invariant.py`. It runs random schedules of faults against the whole pipeline: duplicates, drops, reordering, delays, rate limits, expired tokens, failed pages, schema changes, downtime and late statements. After every step it checks three things against the truth tables of the simulated vendors, which the console never reads:

1. a cell marked verified equals the truth
2. a total marked verified equals the sum of the truth of its cells
3. when nothing is lost for good, every cell reaches verified once the system is quiet

200 schedules run on every pull request and 2000 every night. The seed prints on failure.

## A short tour

1. Sign in as Dana Whitlock. **Today** lists the posts that are due, by account and format, with the reason for each state. The table at the top shows the load of each operator, and beside it the accounts with no backup.
2. Open **Portfolio**. Press any number. The panel says where it comes from and whether it is verified. Change the period, then look at the address: every filter lives there, so a view can be sent to someone.
3. Open a creator. The charts draw one point per day. A day that is not verified is drawn hollow, a day with no figure leaves a gap, and every chart has its table.
4. Open **Accounts**. Mark an operator out and the page says which accounts have nobody to post for them. Select those accounts and reassign them, with a handoff note.
5. Open **Health**. Report an incident on an account. Its account manager becomes the owner, the account is marked, and every step is on a timeline that cannot be rewritten.
6. Open **Reports**. Download the workbook. Every value has its status in the column beside it, and the second sheet says where each column comes from. Press **Write the sheet now**, then **Read it back now**: the agency sheet is compared, cell by cell, with what was written.
7. Sign out, then sign in as Avery Lindholm. Open **Chaos** and press **Run the full drill**. Five vendors break in five different ways.
8. Open **Systems**. Within half a minute YouTube says needs reconnect, Instagram says degraded, and the webhook table counts the duplicates. Revenue has not changed.
9. Open **Alerts**. Two alerts wait for a person, each with an owner, a backup and a runbook. Under the table each alert has a first note: what the stored values confirm, what is not known, and one proposed action. Nothing runs until someone approves it.
10. Or let the console walk you through it: **Drills** has the same failure as a guided drill, with what to do, what to look for and how to recover, and a record of who has done it.
11. Follow the runbook for YouTube: wait for the fault to clear, press **Reconnect**, and watch the alert resolve itself. Five minutes after an approved action, the note says whether the alert cleared.

![Systems during the drill](docs/screenshots/systems-broken.png)

![Alerts during the drill](docs/screenshots/alerts.png)

More pictures are in `docs/screenshots/`: a creator page, the chaos page, a runbook, the dark theme and the board at phone width.

## How it works

One container runs three processes: the web service, a worker with a job queue in Postgres, and the emitter of the simulated vendors. One Postgres holds two schemas. `app` is the console. `upstream` is the vendor side, and nothing in the console reads it: the connectors reach the vendors over HTTP with tokens, pages, rate limits and signed webhooks, the way they would reach a real one.

- A webhook is written to the inbox before anything else. The same delivery five times has one effect, and deliveries in any order give the same state.
- Jobs are leased. Two workers never run one job, an expired lease is taken over, and a job that keeps failing ends as a dead job that a person can replay.
- Every schedule, alert rule and integration has an owner and a backup, and every alert has a runbook. They are rows in the database, shown on the Systems page.
- Every access decision is made by the service, from the session. A creator outside the scope of a role answers 404.
- One vendor has no interface for its statement, only a page behind a sign in. A browser job in GitHub Actions signs in every morning, downloads the file, checks its trailer line and hands it in. When the page changes the job stops, keeps a screenshot and a trace, and an alert opens. It never hands in a file it could not check.
- A model writes the first note on an alert, when a key is set and the budget of 50 cents a day is not used up. It sees identifiers, numbers and states, and no name, email or handle. Plain code checks every fact of the note against the database and takes out what does not hold. Without a key the same note is written from the rules, and the note says so.

`docs/migration.md` tells how a script that one person ran by hand became a job of this pipeline, with the numbers of ninety days run through both.

## Where to read more

| For | Read |
| --- | --- |
| How three sentences became a spec | `docs/requirements.md` |
| Three diagrams, and what each decision costs | `docs/architecture.md`, `docs/decisions/` |
| Every table, column and metric with its SQL | `docs/data-dictionary.md` |
| Keeping it running without its author | `docs/HANDOFF.md` |
| Reading the console, for people who are not engineers | `docs/operator-guide.md` |
| What to do for an alert, and for five failures that cannot raise one | `docs/runbooks/` |
| What went wrong, with what is known and what is not | `docs/incidents/` |
| What was practiced, with the minutes | `docs/drills/` |
| What an AI assistant got wrong and what caught it | `docs/ai-review-log.md` |
| Each ability this kind of work asks for, and where it is | `docs/coverage.md` |
| Settings, environments and secrets | `docs/environments.md` |
| Release notes | `CHANGELOG.md` |

## How it was built

I built this with the help of an AI coding assistant (Claude Code), from a written plan of nineteen steps. The rules the assistant works under are in `AGENTS.md`. Every change went through a pull request with green CI, and the commits carry the co author line. I answer for every line that is merged.

Tests alone did not find everything. Each of these came from running the real processes or from looking at real pages, and each has a test now.

| Found by | What was wrong |
| --- | --- |
| The first start of the real processes | Every job failed with "No handler is registered". The worker file was loaded twice. 217 tests had passed, because all of them drove the worker as an object. |
| The same start | The worker started before the web process was listening. |
| Measuring with ninety days loaded | A thirty day roll up took 400 ms. The planner sorted the whole cell table on disk. It takes 49 ms since migration 0005. |
| Measuring memory | The supervisor used 98 MB because it imported the boot code. It uses 16 MB now. |
| Timing the property test | Every roll up took 0.6 s on sixty cells. Postgres compiled each query before running it. With that off for the connection it takes milliseconds. |
| A test on a clock that stands still | A repair that finished in the same instant as its deadline carried no restated mark. |
| The full drill on the real page | The duplicates fault showed no duplicates, because no sale fell into its three minutes. |
| The same drill | A dead letter in a shape nobody can read could never be closed. |
| axe in a real browser | Four accessibility faults that the unit tests had not seen. |
| Reading a screenshot for this page | A total across five platforms named one platform as its source. |
| The browser tests in CI, on a slower machine | Press a tab, pick a filter at once, and the tab was gone from the address. |
| The same run, with the history still loading | One of the four accessibility fixes was incomplete. It had only been checked on a page where every number was verified. |
| The container log of that run | A browser that left in the middle of a request was logged as a server error, twice. |
| The first deploy | The database password held an @. The address split at that sign, and the driver printed the tail of the password in the host log. The service now refuses such an address and keeps driver text out of the boot log. The note is in `docs/incidents/`. |
| The first build of the backup test in CI | The runner had newer Postgres client tools than its server. A backup made that way could not have been read back into the version it came from. Both scripts now insist on tools of the server version. |
| Looking for the test behind each alert rule | Five of the thirteen rules had a check and a runbook, and no test that the alert opens. |
| Reading a runbook in the console instead of in an editor | Six runbooks used tables and bold text, which the console does not draw. One told people to press a button that does not exist. |
| The first call with a real model key | The answer was cut off at its length limit and was still shown as a note. The checks behind the model held, and nothing ran. The note is in `docs/incidents/`. |
| A red check on a change of five cron lines | The agency sheet could be read back while it was being written. |
| A reader who followed the handoff page from a fresh clone | Twenty four points about the page, and four faults in the product: a run in flight shown as failed, a resolved alert that still offered Approve, an error text nobody could read, and a local run that listened on every address. |
| Reading the note of a live drill an hour later | The fix for that error text had taken the kind of an error away from the model. The note is in `docs/incidents/`. |
| The first live drill of a failing statement job | The step that keeps the screenshot and the trace was skipped, because a pipe hid the failure. The nightly backup had the same pipe, and a backup that failed would have been a green run. |
| The same drill | The note of the model could not name the step that failed. It had never been shown the title of the alert. |

`docs/ai-review-log.md` has the whole list, with the checklist every change is read against and what was rejected.

By hand: the accounts on the host and on the database, the secrets, the model key and the tags. Five issues labeled `owner` are open. Those are changes I make without the assistant.

## Run it locally

You need Python 3.12 or newer with `uv`, Node 22 with `pnpm`, and an empty Postgres 16 database.

```
cp .env.example .env
```

Fill in the three random values and the address of the database. Then:

```
cd ui && pnpm install && pnpm build && cd ..
uv run --env-file .env python -m callboard.supervisor
```

That migrates, seeds the agency, makes ninety days of history on the vendor side and starts the three processes. Open http://127.0.0.1:8000. The first load of the history through the connectors takes about eight minutes. Until it is done, older days say that they are not verified yet.

## Tests

```
uv run pytest -m "not e2e and not property"     # unit, integration, contract, security
uv run pytest -m property                       # the one rule under random faults
cd ui && pnpm test                              # the interface
BASE_URL=http://127.0.0.1:8000 uv run pytest -m e2e    # a real browser against a running service
python3 scripts/smoke.py --base-url http://127.0.0.1:8000
```

| Suite | What it pins |
| --- | --- |
| Unit | Day boundaries across both clock changes, money math, the cadence states, the permission matrix, the rules of the repository itself. |
| Integration | On a real Postgres: one effect for a repeated delivery, the same state for any order, leases, retry and dead letters, every migration up and down. |
| Contract | Each connector against each fault of the simulator. |
| Property | The one rule, as described above. |
| Security | No route answers without a session, scope answers 404, a foreign origin and a bad signature are refused, the logs hold identifiers and no personal data. |
| End to end | Sign in per role, the board, a number opened, every page through axe at 1440 and 390 px in both themes, an export opened and checked, the sheet written and read back, one vendor broken and brought back. |
| Smoke | Any address: health, the release, sign in, one roll up with the whole contract on every figure, freshness, sign out. One line per check. |

CI runs all of it on every pull request. The image job builds the container, starts it on an empty database the way the host does, and runs the smoke test and the browser tests against it. CI also checks the licence of every dependency against an allow list, scans every commit for secrets, and warns about known vulnerabilities.

## Deploy

One web service on Render from `render.yaml`, and one Postgres on Supabase. A merge to `main` deploys, and only after every check on that commit has passed. The new container migrates under a lock before it takes traffic. One thing goes around that gate: saving a setting on the host deploys the newest commit at once.

To roll back, revert the merge. Done for real on 28 November, that took 17 minutes 40 seconds from the decision to a green smoke test, and sixteen and a half of those minutes were the checks. `docs/drills/2026-11-28-rollback.md` has the record and what it taught.

A nightly workflow dumps the database and encrypts the file. A weekly one restores the newest dump into an empty database and compares every table with a list that was written beside it. Both have run against the live database, and the result of each restore is on the Drills page.

An outside monitor, a GitHub Actions workflow, runs the smoke test against the live address every fifteen minutes. It opens one issue labeled `incident` when the check fails, closes it on recovery, and posts every result to the console, so the Systems page shows uptime as seen from outside.

## Monthly cost

| Item | Dollars a month |
| --- | --- |
| Render web service, 0.5 CPU and 512 MB | 7 |
| Supabase Postgres, free plan | 0 |
| GitHub Actions on a public repository | 0 |
| The model, stopped by its budget of 50 cents a day | 15 at the very most |
| Total | 7, and what the model uses |

The first note the model wrote cost 0.17 cents. By 22:43 on the first day it had written six notes in 28 calls, for 1.24 cents. The free database plan has no automatic backup, which is why the nightly workflow exists.

## What is not built

Version 1.0.0 is both phases of the plan. These parts of the plan are not in it:

- The weekly readout per creator, written by a model. The model is used for one thing, the first note on an alert.
- Row level security in the database, as a second lock behind the permission check of the service. Access is decided in one place, on the service, and tested there.
- A serverless function as the front door for webhooks. Deliveries go straight to the service.
- The Google backend of the sheet sync. The sync, the read back and the alert work against a workbook file, and the Reports page says that this is what the deployment keeps.
- A connector to a real platform interface. Every vendor is simulated.
- A state on the board for a post that cannot be made because its account is banned or locked. Such a post shows as due or missed today.
- Warnings for an account that is running out of prepared content.
- Search does not look through incidents.

Not done, and worth knowing:

- Nothing was measured under load. Two hundred accounts and about 1,800 events a day are not high volume.
- The schedules of the code host are best effort. On the first day the first scheduled run came hours late. The console raises its own alert when the outside monitor or the statement job goes silent. It has no such alert for the nightly backup yet. A backup that fails is a red run on the code host. A backup that never starts shows nowhere.
- The lamp of a vendor that is asked once a day, for the statement or the link summary, says ok when its job found nothing to ask. A vendor that goes down between two statements shows when the next one is due. The numbers of that day stay unverified until then, and the late statement alert opens.
- The changed handoff page has not been read by a second new reader.

Left out on purpose:

| Not built | Why |
| --- | --- |
| Real platform connections | They need business review and real creator accounts. The simulator makes every failure repeatable. |
| Reading any real site by automation | It is against the terms of those sites. |
| Content tools and fan chat tools | A different product. |
| Payments and invoices | Moving money adds risk and shows nothing here. |
| A phone application | The console is a desk tool. It stays usable at phone width. |
| Microservices, Kubernetes, a message broker | One service and one database are easier to support. |
| Real email | Alerts stay in the console and one optional webhook. |
