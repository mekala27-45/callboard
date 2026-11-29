# What the work asks for, and where each part is

A role that keeps internal tools and data pipelines running asks for a list of abilities. This page takes that list, in our own words, and puts beside each line the part of Callboard that answers it, where to look, and the test that holds it. A line that is not built says not built.

The live address is <https://callboard-8m5k.onrender.com>. Pages are named the way the navigation names them.

## Dashboards and internal tools

| What is asked | What answers it | Where to see it | Test |
| --- | --- | --- | --- |
| Take a dashboard or an internal tool from a first vague request to production | Three sentences became a spec, a console and a live site | `docs/requirements.md`, the live address | `tests/e2e/test_board.py`, `scripts/smoke.py` against the live address |
| Admin tools and workflow screens | Systems for every connection, schedule and run. Accounts for who covers what. Health for an incident from report to end. Alerts for a note and its approval | Systems, Accounts, Health, Alerts | `tests/integration/test_accounts_api.py`, `tests/integration/test_incidents_api.py`, `tests/integration/test_triage.py` |
| Front and back end code that can be kept up | A typed service and a typed console with one contract between them. The interface types are generated from the service, and a check fails when they drift | `openapi.json`, `ui/src/api/schema.d.ts` | The jobs service and interface in `.github/workflows/ci.yml` |
| Complex states made easy to act on | Four lamps, each with a shape and a word. Every integration says what to do next | Systems, `docs/operator-guide.md` | `ui/src/pages/Systems.test.tsx`, `tests/e2e/test_break.py` |
| Sign in and permissions | Five roles. Every access decision is made by the service from the session. Out of scope answers 404 | Sign in as each demo role | `tests/security/test_access.py`, `tests/e2e/test_sign_in.py` |
| Forms and validation | The incident form and its moves, checked field by field on the service, with the reason beside the field | Health | `tests/unit/test_health_rules.py`, `ui/src/pages/Health.test.tsx` |
| Search and filters | Search and filters on Portfolio and Accounts, kept in the address so a view can be shared | Portfolio, Accounts | `ui/src/pages/Portfolio.test.tsx`, `ui/src/pages/Accounts.test.tsx` |
| Reports and exports | A workbook and CSV with a status beside every value and a sheet that says where each column comes from | Reports | `tests/integration/test_reports.py`, `tests/e2e/test_reports.py` |
| Improve existing code without breaking daily work | An old script was replaced after ninety days of both side by side, with every difference explained to the cent | `legacy/`, `docs/migration.md` | `tests/legacy/`, `tests/integration/test_legacy_cutover.py` |
| Change a schema under a running system | Three releases on 28 November added tables to the live database. A migration only adds, and the release before it keeps working. No schedule missed its window: that alert did not open | `callboard/db/migrations/`, Alerts with the resolved ones | `tests/integration/test_schema.py` |

## Interfaces, data and integrations

| What is asked | What answers it | Where to see it | Test |
| --- | --- | --- | --- |
| Web services | The service behind the console, with one contract | `callboard/web/`, `openapi.json` | `tests/integration/test_board_api.py` |
| Webhooks | An intake that checks the signature, stores the delivery before anything else, and answers | `callboard/ingest/inbox.py`, Systems, the webhook table | `tests/integration/test_inbox.py` |
| Scheduled jobs and a queue | A queue in Postgres with leases, retries and dead letters, and a scheduler that runs a missed schedule once | `callboard/queue/`, Systems | `tests/integration/test_queue.py` |
| Integrations | One connector for seven vendors: tokens, paging, waiting when asked, refusing to knock on a closed door | `callboard/ingest/vendor.py`, `callboard/ingest/pulls.py` | `tests/contract/test_connectors_under_faults.py` |
| Workflows in the database | An incident with states and moves. An approval tied to the note it was given for | Health, Alerts | `tests/integration/test_incidents_api.py`, `tests/integration/test_triage.py` |
| Relational data and queries | Thirty six tables with their rules in the database, two reconciliation functions, and every metric with its SQL | `docs/data-dictionary.md` | `tests/integration/test_schema.py`, `tests/integration/test_dictionary_sql.py` |
| Duplicates, missing records, rate limits, expired access, partial failures, upstream changes | Eleven fault switches on simulated vendors. Each one has a test, and an admin can turn each one on | Chaos, as the admin | `tests/simulator/test_fault_switches.py`, `tests/contract/test_connectors_under_faults.py` |
| Reconcile with the controlling source | Events against the daily statement, event by event. Clicks against the count of the link service. A break is repaired or raised | A creator page, a day with a break | `tests/contract/test_connectors_under_faults.py` |
| No misleading number reaches the team silently | The one rule: a number is verified or says that it is not. A total leaves out what it cannot vouch for and says how much | Press any number | `tests/property/test_invariant.py`, 200 random fault schedules on every pull request and 2000 every night |

## Testing, release and reliability

| What is asked | What answers it | Where to see it | Test |
| --- | --- | --- | --- |
| Reproduce, find the cause, repair, verify the outcome | Four incident notes for things that happened, each with what is known and what is not. Three have a test that holds the fix. The fourth is not closed | `docs/incidents/` | `tests/integration/test_service_shell.py`, `tests/integration/test_triage.py` |
| Tests that are worth their time | Unit, integration on a real Postgres, contract, property, security, browser, smoke. The README says what each one pins | `README.md`, Tests | All of it runs on every pull request |
| Controlled test data before a live change | Two sandbox creators with known answers, a simulator with a seed, and a shadow run of the old report against the new one | `callboard/world.py`, `scripts/legacy_shadow.py` | `tests/unit/test_world.py`, `tests/legacy/` |
| Review | Every change is a pull request with what, why, risk, test evidence and rollback, and five checks | The closed pull requests | `.github/workflows/ci.yml` |
| Monitoring | A check from outside every 15 minutes that opens an issue when it fails, and an alert in the console when it goes silent | Systems, uptime | `tests/integration/test_smoke.py`, `tests/integration/test_alerts.py` |
| Rollback | A revert through a pull request, done for real and timed | `docs/drills/2026-11-28-rollback.md` | The smoke test on the reverted release |
| Recovery | A nightly encrypted backup and a weekly restore that compares every table. Both ran against the live database | Drills, `docs/drills/2026-11-28-backup-and-restore.md` | `tests/integration/test_backup_restore.py` |
| Logs | One line of JSON per event with a correlation id. No secret and no personal data | `callboard/log.py` | `tests/security/test_access.py`, the log check in the image job |
| Alerts | Thirteen rules as data, each with a severity, an owner, a backup and a runbook. An alert resolves itself | Alerts | `tests/integration/test_alerts.py` |
| Health checks | Three routes: alive, ready, and which commit is live | `/healthz`, `/readyz`, `/status` | `tests/integration/test_smoke.py` |
| Ownership | Every schedule, rule and integration names an owner and a backup | Systems, the registry | `tests/integration/test_alerts.py` |
| Less dependence on one person | Six drills with a record of who did each, and a handoff page that a new reader followed from an empty database | Drills, `docs/HANDOFF.md`, `docs/drills/2026-11-28-handoff-page-test.md` | `tests/integration/test_drills_api.py` |

## AI assisted engineering

| What is asked | What answers it | Where to see it | Test |
| --- | --- | --- | --- |
| Use AI tools to build | Built with an AI coding assistant, said openly, under written rules | `README.md`, `AGENTS.md` | |
| Review what an AI tool writes | A checklist of six questions and a log of what review caught, with real entries only | `docs/ai-review-log.md` | |
| Check licences and secrets | A licence check against an allow list and a secret scan over every commit. Both fail the build | `scripts/check_licences.py`, the job secrets in CI | `tests/unit/test_licences.py` |
| AI features with source checks | A first note on every alert. Each fact cites stored values, and plain code compares them. A fact that fails is taken out and counted | Alerts, First notes | `tests/unit/test_triage_rules.py`, `tests/integration/test_triage.py` |
| Human approval | Nothing runs on the word of the model. A person approves one of six actions for the note as they read it | Alerts, a note with a proposed action | `tests/integration/test_triage.py` |
| A feature that still works without the model | With no key, over budget, or when the model fails or is cut off, the rules write the note and say why | Reports, The model | `tests/integration/test_model_provider.py` |
| A weekly readout written by a model | Not built | | |
| Sensitive data stays where it belongs | Secrets only on the host and in the repository secrets. The model gets identifiers, numbers and states. A request that holds a name, an email, a handle or a secret is not sent | `callboard/ai/redact.py` | `tests/integration/test_triage.py`, the scan of every request |

## Documents and team support

| What is asked | What answers it | Where to see it |
| --- | --- | --- |
| Setup | How to run it on your own machine, tested by a new reader | `README.md`, `docs/HANDOFF.md` |
| Diagrams | The system and its neighbors, the life of one event, the release path | `docs/architecture.md` |
| Data definitions | Every table, column and metric, written from the models, with a test that keeps it current | `docs/data-dictionary.md` |
| Release notes | In plain words, per version | `CHANGELOG.md` |
| Recovery | Eighteen runbooks with the same five parts | `docs/runbooks/` |
| Handoff | If I am out tomorrow | `docs/HANDOFF.md` |
| Confirmed facts, unknowns, risks and decisions in plain words | Incident notes and decision records with fixed parts. An unknown is written down as an unknown | `docs/incidents/`, `docs/decisions/` |
| Train teammates | A guide for people who are not engineers | `docs/operator-guide.md` |
| Tested backup coverage | Who covers which account on which day, and drills that record who can do what | Accounts, Drills |

## Tools named as helpful

| Tool | Where it is used |
| --- | --- |
| Flask or FastAPI | FastAPI for the service. Flask in the stand in for the old script |
| React or Next.js | React with TypeScript |
| PostgreSQL, Supabase, SQLite | Postgres on Supabase. SQLite in the stand in for the old script |
| Cloud deployment | One web service on Render, deployed by a merge after every check |
| Job runners and scheduled pipelines | A queue and a scheduler in Postgres, and five scheduled workflows on GitHub Actions |
| Serverless functions | Not built. A function as the front door for webhooks was planned and cut |
| Browser automation | A browser job that downloads the statement from a portal and fails loudly when the page changes. It was run against a changed portal on the live system, and the first run found a fault in its own workflow: `docs/drills/2026-11-28-the-statement-job-against-a-changed-portal.md` |
| Google Workspace | Partly. The sheet sync, the read back and the alert work against a workbook file. The Google backend is not built |
| Reporting | The roll up, the scorecards, the reliability table, the morning report |
| High volume | Two hundred accounts and about 1,800 events a day in the demo. That is not high volume, and nothing here was measured under load |
| Replace fragile local processes | The migration away from the old script, with its numbers |
