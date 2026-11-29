# Environments

The same image runs in three places: on a laptop, in CI and on the live host. Only the values below differ.

## Values the service reads

| Name | Needed | What it is |
| --- | --- | --- |
| `DATABASE_URL` | yes | A Postgres connection string. On the live host it is the session pooler string of the hosted database, the one on port 5432. Give the database a password of letters and digits. A sign such as an @ splits the address, and the service refuses an address it cannot read. |
| `SECRET_KEY` | yes | Seals integration tokens and credentials before they are stored. |
| `WEBHOOK_SECRET` | yes | Signs webhooks on the vendor side and checks them on ours. |
| `MACHINE_TOKEN` | yes | The bearer token of the outside monitor. The simulated vendors also derive their client secrets from it. |
| `DEMO_MODE` | no | `1` turns on one click sign in for the seeded demo people, and the fault switches for an admin. Leave it out for a real deployment. |
| `ENVIRONMENT` | no | A label for logs: `local`, `ci` or `live`. |
| `PUBLIC_BASE_URL` | no | The address people use. The host sets `RENDER_EXTERNAL_URL`, which is read when this is not set. Cookies are marked secure when it starts with `https`. |
| `PORT` | no | The port the web process listens on. The host sets it. The default is 8000. |
| `HOST` | no | The address the web process listens on. The default is every address, which a container needs. For a run on a machine of your own, `127.0.0.1` keeps it to that machine. `.env.example` sets it. |
| `INTERNAL_BASE_URL` | no | Where the worker finds the web process. The default is `http://127.0.0.1:PORT`, which is right for one container. |
| `WEBHOOK_TARGET` | no | Where the simulated vendors send their webhooks. The default is the internal address. |
| `STATIC_DIR` | no | Where the built interface is, when it is not the copy inside the image. |
| `ALERT_WEBHOOK_URL` | no | If set, every alert that opens is also posted there as `{"text": "..."}`, the shape a chat webhook accepts. |
| `ANTHROPIC_API_KEY` | no | Nothing reads it yet. It is for the agents of the second phase, which fall back to rules without it. |

A missing required value stops the service at boot with a message that names it.

## What each environment may hold

| Environment | Data |
| --- | --- |
| Local | The seeded fictional agency and what the simulated vendors generate. |
| CI | The same, made new for every run and thrown away with the runner. |
| Live | The same. The live site is a demo. |

No environment holds a real person, creator, account or sale. Every handle ends in `_demo`: a test checks the seed, and a constraint in the database refuses any other handle. The day this system is pointed at a real vendor, `DEMO_MODE` goes off, and with it the one click sign in and the fault switches.

## Who may change what

| What | Who | How |
| --- | --- | --- |
| Code on `main` | The owner of the repository | A pull request with green CI. A branch rule that enforces this is not set yet. |
| The live service | Nobody by hand | A merge to `main` deploys it, after every check has passed. |
| Settings and secrets of the live service | The owner | In the dashboard of the host. Never through CI, a script or a chat. |
| The schema of the live database | The migrations | The boot step runs them under a lock. Nobody runs SQL by hand on the live database. |
| Schedules, alert rules, owners and backups | The seed or a migration | They are rows. A change to them is reviewed like code. |
| The repository secrets | The owner | In the settings of the repository. |
| Faults on the simulated vendors | An admin, in demo mode only | On the Chaos page. Every fault clears itself after ten minutes at most. |
| An AI coding tool | Opens pull requests | Under the rules in `AGENTS.md`. It holds no secret and does not touch the dashboard of the host. |

## Where secrets live

- On the live host: in the environment settings of the service. The host makes `SECRET_KEY`, `WEBHOOK_SECRET` and `MACHINE_TOKEN` itself when the blueprint is first applied. `DATABASE_URL` and `ANTHROPIC_API_KEY` are typed in by hand.
- For GitHub Actions: in the repository secrets, copied in by hand. The monitor needs `MACHINE_TOKEN`, the same value the host holds.
- Nowhere else. Not in the repository, a log, a test fixture, a prompt or a chat. The tests make their own random values on every run. CI makes its own for the image job.

`.env.example` lists the names with no values. A local `.env` is ignored by git.

## Local

```
cp .env.example .env        # fill in the three random values and the address of an empty database
uv run --env-file .env python -m callboard.supervisor
```

That one command migrates, seeds the fictional agency, generates ninety days of history on the vendor side and starts the three processes. The first load of that history through the connectors takes about eight minutes on a laptop. Open http://127.0.0.1:8000.

To work on the interface with hot reload, run `pnpm dev` in `ui/` next to it. Vite sends `/api` to port 8000.

## CI

Every pull request runs five jobs.

| Job | What it does |
| --- | --- |
| service | ruff, mypy, the boundary check, the contract on file against the code, the licence of every Python package, the tests on a real Postgres, and a warning for known vulnerabilities |
| invariant | the one rule under 200 random fault schedules |
| interface | the generated types against the contract, eslint, tsc, vitest, the build, the licence of every package, and a warning for known vulnerabilities |
| secrets | gitleaks over every commit |
| image | builds the container, starts it on an empty Postgres the way the host does, runs `scripts/smoke.py` against it, then the browser tests |

The smoke test passes only when every simulated vendor has been pulled through the real HTTP path inside the container. The first start must log no error. The browser tests come after that check, because the last of them breaks a vendor on purpose.

## Live

One web service on Render (0.5 CPU and 512 MB, Docker runtime, `render.yaml`) and one Postgres on Supabase.

A deploy goes like this:

1. A pull request is merged into `main`.
2. CI runs on the merge commit. Render starts a deploy only when every check has passed (`autoDeployTrigger: checksPass`).
3. The new container boots: it waits for the database, migrates under a lock, and starts the web process, then the worker and the emitter.
4. Render moves traffic to the new container when `/healthz` answers, then stops the old one about a minute later.
5. The outside monitor runs the smoke test every fifteen minutes and posts the result to the console. `/status` shows the commit that is live.

Three things follow from step 4, where two releases run side by side for a minute or two.

- A migration must leave the release before it working. Add first, remove one release later.
- The hosted pooler allows fifteen sessions. One container keeps six open when it is quiet (web 2, worker 3, emitter 1) and borrows at most six more while busy, so two containers fit. If the log ever shows `max clients reached`, raise the pool size in the database settings of the host.
- Both workers take jobs from the same queue during the overlap. Leases and idempotent handlers make that safe. The scheduler and the emitter each run under a lock, so only one of each is active.

The overlap was seen once on the live system, on 28 November: a job was taken by a worker of the old release 70 seconds after `/status` first reported the new one. The stored error of that run was in the form only the old release wrote.

To roll back, revert the merge on `main`. The revert is a commit like any other and deploys the same way. Render can also redeploy an earlier build from its dashboard, which is faster and skips CI, so use it only when the site is down.

One thing goes around step 2. Saving a value in the settings of the host starts a deploy of the newest commit on `main` at once, whether its checks have finished or not. That was seen on 28 November: a key was saved four minutes after a merge, and the merge was live before its checks were done. The tree had passed every check on its pull request, so nothing went wrong. Do not save a setting while a merge is still in the checks, unless that is what you want.

## If a secret has to change

- `WEBHOOK_SECRET`: change it in the host settings and redeploy. Both sides read the same value, and a delivery is signed when it is sent, so nothing else is needed.
- `SECRET_KEY` or `MACHINE_TOKEN`: change it and redeploy. Stored credentials no longer open or no longer match, so boot writes them again (`boot.done` logs `credentials_resealed`). An integration that was already refused in between shows `needs reconnect` on the Systems page. Reconnect it there. With real vendors a person would type the new credentials instead. Update the repository secret too when it is `MACHINE_TOKEN`.
