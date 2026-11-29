# Build state

Updated at the end of every step. A new session starts here.

## Where the build stands

Both phases are built and live at https://callboard-8m5k.onrender.com on Render, with the
database on Supabase. Version 1.0.0.

Two tags wait for the owner, because the build workspace could not push a tag. `v0.1.0`
belongs on commit 9e667dc, the merge of pull request 7. `v1.0.0` belongs on the commit
that main is at when the last pull request of step 19 has been merged.

```
git fetch origin
git tag -a v0.1.0 9e667dc -m v0.1.0
git tag -a v1.0.0 origin/main -m v1.0.0
git push origin v0.1.0 v1.0.0
```

Five issues labeled `owner` are open. They are for the owner to do by hand, without the
assistant. Do not solve them in a session.

## Steps

```
Phase 1
 1  scaffold service, interface, ci, docker, agents and state files      done
 2  schema, migrations and the seeded world                              done
 3  upstream simulator with truth tables and fault switches              done
 4  inbox, idempotent processing, queue, scheduler, run log              done
 5  trust layer, figure contract and the invariant test                  done
 6  sign in, roles, permission matrix, audit log, demo mode              done
 7  deploy to render and supabase; smoke test; outside monitor           done
 8  console: today, portfolio, creator, systems                          done
 9  alerts with owners and runbooks; chaos page; the full drill          done
10  end to end tests, axe, readme with screenshots; tag v0.1.0           done, the tag waits for the owner

Phase 2
11  accounts and coverage, health incidents, forms, search, filters      done
12  reports, exports with provenance, sheet sync with file adapter       done
13  model provider, budget, redaction, rule based floor                  done
14  triage agent, verifier, approvals, follow up check                   done
15  readout agent with the claim renderer                                cut, by the cut order
16  legacy stand in, characterization tests, shadow run, cutover         done
17  browser automation statement job; drills page; serverless front door done, the front door is cut
18  rollback drill, backup and restore drill, second lock                done, the second lock is cut
19  documents, coverage map, handoff test, five owner issues; tag v1.0.0 done, the tag waits for the owner
```

## After a deploy

1. Check that `/status` on the live address reports the commit on `main`.
2. Run `python3 scripts/smoke.py --base-url https://callboard-8m5k.onrender.com
   --expect-commit <sha>` and keep its lines.
3. The outside monitor runs every fifteen minutes and needs the repository secret
   `MACHINE_TOKEN`, the same value the host holds. The Systems page shows its results.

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
- The portal change fault has two strengths. At 1 the download arrives cut off. From 2 the
  labels and link names of the portal change. `tests/e2e/test_statement_job.py` runs the
  real job against both.
- The statement job needs the repository secret `MACHINE_TOKEN`, like the monitor. Its trace
  is stopped while the password is typed and sent. The first version stopped only a part of
  the trace and the test found the token in the file.
- A model key that is not a real key counts as no key: the word none on the host means the
  rules write every note. The log line is `ai.floor` with the reason.
- No test calls the model. `tests/integration/test_triage.py` replays written answers. The
  first call with a real key was made on the live system on 28 November. The provider
  accepted the request, and the answer was cut off at its length limit. `docs/incidents/`
  has the note. A real answer with its token counts is still not among the recorded ones.
- The stored error of a run starts with the name of its kind, then a colon, then the message.
  Two readers depend on that form. The evidence for the model takes the kind from the first
  word, and the console takes `GiveUp:` off before it shows the text. Change it for one and
  look at the other. `tests/unit/test_triage_rules.py` holds the three together.
- A run block of a workflow is started with `bash -e`, without pipefail. A script piped into
  `tee` hides how it ended. `tests/unit/test_workflow_rules.py` reads every workflow for that.
  It reads them. It does not run them. The failure path of the statement workflow ran for
  the first time in a drill on 28 November, and it was broken.
- The nightly backup ends red when no backup was made. It is the only workflow that may end
  red on purpose. The monitor and the statement job report to the console instead.
- For a minute or so after a deploy the old release still takes jobs. Seen once: 70 seconds.
- The model is given the title of an alert as `title_line`. A line is no evidence. The check
  takes out a fact that cites one.
- The scheduled workflows of the code host are best effort. The first scheduled run of the
  monitor came five hours after the workflow reached main. Start a workflow by hand when
  its result is needed now: `gh workflow run monitor.yml`.
- Saving a setting on the host deploys the newest commit of main at once, without waiting
  for the checks.
- The backup and the restore need client tools of the major version of the server. The
  live database is Postgres 17. CI and the workspace run 16.
- The seed runs once. A schedule or an alert rule added later reaches a database that is
  already seeded through `sync_catalog`, which boot calls on every start.
- The sheet is a workbook at `SHEET_FILE`. On the host that path is on the disk of the
  instance, which is emptied by every deploy. The next hourly sync writes it again.
