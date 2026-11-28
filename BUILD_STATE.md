# Build state

Updated at the end of every step. A new session starts here.

## Where the build stands

Phase 1 is built. Steps 1 to 6 and 8 to 10 are done. Step 7, the first deploy, is done in
code and waits for the host and the database: the blueprint, the smoke test and the outside
monitor exist, and the live address is not written into `.github/workflows/monitor.yml` yet.

The tag v0.1.0 belongs on commit 9e667dc, the merge of pull request 7. The build workspace
could not push a tag, so it is one command for the owner:

```
git tag -a v0.1.0 9e667dc -m "v0.1.0: the first phase" && git push origin v0.1.0
```

Phase 2 is under way. Steps 11 and 12 are done.

## Steps

```
Phase 1
 1  scaffold service, interface, ci, docker, agents and state files      done
 2  schema, migrations and the seeded world                              done
 3  upstream simulator with truth tables and fault switches              done
 4  inbox, idempotent processing, queue, scheduler, run log              done
 5  trust layer, figure contract and the invariant test                  done
 6  sign in, roles, permission matrix, audit log, demo mode              done
 7  deploy to render and supabase; smoke test; outside monitor           waits for the host
 8  console: today, portfolio, creator, systems                          done
 9  alerts with owners and runbooks; chaos page; the full drill          done
10  end to end tests, axe, readme with screenshots; tag v0.1.0           done, the tag waits for the owner

Phase 2
11  accounts and coverage, health incidents, forms, search, filters      done
12  reports, exports with provenance, sheet sync with file adapter       done
13  model provider, budget, redaction, rule based floor                  next
14  triage agent, verifier, approvals, follow up check
15  readout agent with the claim renderer
16  legacy stand in, characterization tests, shadow run, cutover
17  browser automation statement job; drills page; serverless front door
18  rollback drill, backup and restore drill, second lock
19  documents, coverage map, handoff test, five owner issues; tag v1.0.0
```

## To finish step 7 when the live address exists

1. Write the address into `env: LIVE_URL` in `.github/workflows/monitor.yml` and into the
   Live section of the README.
2. Check that `/status` on the live address reports the commit on `main`.
3. Run `python3 scripts/smoke.py --base-url <address> --expect-commit <sha>` and keep its
   lines. If the address cannot be reached from where you work, start the monitor workflow
   by hand and read its log.
4. Check that the monitor has run on its schedule and that the Systems page shows its result.
   The monitor needs the repository secret `MACHINE_TOKEN`, the same value the host holds.
5. Tag v0.1.0.

## Left out of step 11, and said so in the README

- A cadence state for a post that cannot be made because its account is banned or locked.
- Content runway: warnings on Today and the alert rule for under two days of prepared
  content. Nothing in the simulated world holds prepared content yet.
- Search does not look through incidents.

## Left out of step 12, and said so in the README

- The Google backend of the sheet sync. `callboard/sheets/backend.py` has the interface and
  the file backend. A Google backend has two methods to write, `write` and `read`, and one
  place to be chosen, `backend_for` in `callboard/sheets/sync.py`. It needs a service account
  that the owner creates, and its key goes into the host by hand.

## Notes for the next session

- Local Postgres 16 runs in the workspace. Tests use the database named in TEST_DATABASE_URL.
- There is no Docker daemon in the build workspace. The image is built and run in CI only.
  The three processes run without Docker: `python -m callboard.supervisor`.
- TypeScript is pinned to 6.0 because typescript-eslint 8 does not accept 7.0 yet.
- The whole suite takes about seven minutes. The property test is most of that. While
  working, run `uv run pytest -m "not property and not e2e"`.
- The browser tests need a running service: `BASE_URL=http://127.0.0.1:8000 uv run pytest
  -m e2e`. They take about three minutes. The last one breaks YouTube and brings it back.
- Measured with ninety days loaded: 295 MB across the four processes, a thirty day roll up
  in about 40 ms, the first load of history in about eight minutes.
- The portal change fault is accepted by the simulator and moves nothing yet. The statement
  portal of step 17 gives it something to move.
- For step 13: a model key that is not a real key counts as no key. Fall back to the rules
  and say so in the log.
- The seed runs once. A schedule or an alert rule added later reaches a database that is
  already seeded through `sync_catalog`, which boot calls on every start.
- The sheet is a workbook at `SHEET_FILE`. On the host that path is on the disk of the
  instance, which is emptied by every deploy. The next hourly sync writes it again.
