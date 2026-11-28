# Build state

Updated at the end of every step. A new session starts here.

## Where the build stands

Phase 1, step 1 of 10 done: scaffold.

## Steps

```
Phase 1
 1  scaffold service, interface, ci, docker, agents and state files      done
 2  schema, migrations and the seeded world                              next
 3  upstream simulator with truth tables and fault switches
 4  inbox, idempotent processing, queue, scheduler, run log
 5  trust layer, figure contract and the invariant test
 6  sign in, roles, permission matrix, audit log, demo mode
 7  deploy to render and supabase; smoke test; outside monitor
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

## Notes for the next session

- Local Postgres 16 runs in the workspace. Tests use the database named in TEST_DATABASE_URL.
- There is no Docker daemon in the build workspace. The image is built and run in CI only.
- TypeScript is pinned to 6.0 because typescript-eslint 8 does not accept 7.0 yet.
