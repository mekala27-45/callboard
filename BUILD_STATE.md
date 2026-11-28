# Build state

Updated at the end of every step. A new session starts here.

## Where the build stands

Phase 1, step 6 of 10 done. Step 7, the first deploy, is prepared in code and waits for the
host and the database to exist.

## Steps

```
Phase 1
 1  scaffold service, interface, ci, docker, agents and state files      done
 2  schema, migrations and the seeded world                              done
 3  upstream simulator with truth tables and fault switches              done
 4  inbox, idempotent processing, queue, scheduler, run log              done
 5  trust layer, figure contract and the invariant test                  done
 6  sign in, roles, permission matrix, audit log, demo mode              done
 7  deploy to render and supabase; smoke test; outside monitor           next
 8  console: today, portfolio, creator, systems
 9  alerts with owners and runbooks; chaos page; the full drill
10  end to end tests, axe, readme with screenshots; tag v0.1.0

Phase 2
11  accounts and coverage, health incidents, forms, search, filters
12  reports, exports with provenance, sheet sync with file adapter
13  model provider, budget, redaction, rule based floor
14  triage agent, verifier, approvals, follow up check
15  readout agent with the claim renderer
16  legacy stand in, characterization tests, shadow run, cutover
17  browser automation statement job; drills page; serverless front door
18  rollback drill, backup and restore drill, second lock
19  documents, coverage map, handoff test, five owner issues; tag v1.0.0
```

## What exists

- The service interface for every Phase 1 page: session, today, portfolio, creator, search,
  systems, alerts, runbooks. The React pages that use it are step 8.
- Alert rules, their checks, owners, backups and runbooks. The alerts page is step 9.
- `scripts/smoke.py`, the image job that runs it, and the monitor workflow. The monitor does
  nothing until the live address is written into `.github/workflows/monitor.yml`.

## Not built yet, and named in AGENTS.md

- `scripts/export_openapi.py` and `pnpm gen:api` (step 8).
- `scripts/check_licences.py` (step 10).

## Notes for the next session

- Local Postgres 16 runs in the workspace. Tests use the database named in TEST_DATABASE_URL.
- There is no Docker daemon in the build workspace. The image is built and run in CI only.
  The three processes can be run without Docker: `python -m callboard.supervisor`.
- TypeScript is pinned to 6.0 because typescript-eslint 8 does not accept 7.0 yet.
- The whole suite takes about seven minutes. The property test is most of that. While
  working, run `uv run pytest -m "not property"`.
- Measured with ninety days loaded: 295 MB across the four processes, a thirty day roll up
  in about 40 ms, the first load of history in about eight minutes.
