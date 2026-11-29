# Architecture

Three pictures and the decisions behind them. Each decision has a dated record under `docs/decisions/` with the options that were weighed.

## The system and its neighbors

```mermaid
flowchart LR
    people["Operators, managers, finance"]
    subgraph container["One container on the host"]
        web["web: the service and the console"]
        worker["worker: the queue and the scheduler"]
        emitter["emitter of the simulated vendors"]
        vendors["simulated vendors: five platforms, the subscription platform, the link service, a portal"]
    end
    store[("Postgres: schema app, schema upstream")]
    actions["GitHub Actions: checks, monitor, statement job, backup, restore"]
    model["Model provider"]
    sheet["The agency sheet"]

    people -->|browser| web
    web --> store
    worker --> store
    emitter --> store
    worker -->|pulls over HTTP| vendors
    emitter -->|signed webhooks| web
    worker -->|one door, identifiers and numbers only| model
    worker -->|write, then read back| sheet
    actions -->|smoke test and its result| web
    actions -->|browser job through the portal| vendors
    actions -->|nightly dump| store
```

What the picture does not show:

- The vendors are simulated and run inside the web process, under `/upstream`. The console still reaches them over HTTP with real tokens and real signatures, and never reads their tables. A script enforces that boundary. Replacing a simulated vendor with a real one changes an address and a credential.
- The three processes are started by a small supervisor. If one stops, all stop and the host starts a fresh container.
- Every process reads time from one clock object. Tests replace it, which is how a test can live through days of faults without waiting for them.

## The life of one event

From a payment on the subscription platform to a number a person may rely on.

```mermaid
sequenceDiagram
    participant V as Subscription platform
    participant I as Webhook intake
    participant Q as Queue and worker
    participant T as Trust layer
    participant C as Console

    V->>I: delivery, signed, at least once
    I->>I: check the signature, store the delivery by its id
    I-->>V: accepted
    Note over I: the same delivery again only counts a duplicate
    I->>Q: job for the delivery
    Q->>Q: check the shape, set aside what does not fit
    Q->>T: store each event once by its id, refresh the cells of its day
    T->>C: the cell is unverified, the statement is not in yet
    Note over V,Q: the day closes, the statement is due by 4 AM
    Q->>V: pull the daily statement
    Q->>T: store the lines, compare event by event
    alt both sides agree
        T->>C: the cell is verified
    else an event is missing
        T->>V: ask for it again
        V->>I: delivery again
        T->>C: verified and marked as restated
    else the difference stays
        T->>C: mismatch, and an alert after the grace period
    end
```

The rules that make this safe:

- The inbox is written before anything else. A delivery that was accepted cannot be lost by a crash in the next step.
- Two unique keys carry the idempotence: the delivery id per source, and the event id. The same delivery five times has one effect, in any order.
- The cells of a day are recomputed as a whole from the base tables, under a lock per kind and day. A cell never holds a value that its status was not decided for.
- Only the trust layer writes `figure_status`. Every total starts from the list of cells that should exist, so a cell that was never written counts as left out and never as zero.
- The day of an event is the agency day of the moment it happened, not of the moment it arrived.

## Release and rollback

```mermaid
flowchart TD
    change["A branch and a pull request"] --> checks{"Five checks: service, invariant, interface, secrets, image"}
    checks -- red --> change
    checks -- green --> merge["Merge to main"]
    merge --> again{"The same checks on the merge commit"}
    again -- red --> stop["Nothing is deployed"]
    again -- green --> build["The host builds the image and starts a new container"]
    build --> boot["Boot: wait for the database, migrate under a lock, seed, record the release"]
    boot --> live["The new container takes traffic, the old one stops"]
    live --> smoke{"The status route reports the commit, then the smoke test"}
    smoke -- green --> done["Released"]
    smoke -- red --> revert["Revert the merge through a pull request"]
    revert --> again
```

- The image check builds the same container the host builds, starts it on an empty database and drives it with a browser. Most bad releases stop there.
- For a minute or two the old and the new container run side by side on one database. So a migration only adds, and the release before it has to work on the new schema. A revert of the code never needs the schema to go back.
- A rollback is a revert. It takes the same road as any change, so it takes about as long as a deploy. `docs/drills/` has the record of doing it, with its minutes.

## Where the code lives

| Package | What it holds | What it may not do |
| --- | --- | --- |
| `callboard/domain` | Pure rules: days, money, cadence, health, triage, permissions | Import the web, the database or HTTP |
| `callboard/ingest` | Inbox, connectors, pulls, the statement | Read the vendor tables |
| `callboard/trust` | Cells, breaks, roll ups, the sweep | Be changed without a test that fails first |
| `callboard/queue` | Jobs, leases, schedules, the worker | |
| `callboard/db` | The models, the migrations, the seed of the demo agency | Change a migration that has been released |
| `callboard/ops` | Alert rules, audit, coverage, pruning | |
| `callboard/ai` | The door to the model, redaction, evidence, triage, actions | Send a name, an email, a handle, a token or typed text |
| `callboard/reports`, `callboard/sheets` | Exports with provenance, the sheet and its read back | |
| `callboard/web` | Routes, sessions, the permission check on every route | Decide access anywhere but on the service |
| `callboard/upstream` | The simulated vendors and their fault switches | Be imported by anything outside itself |
| `ui/` | The console: React and TypeScript, types generated from the service contract | |

`scripts/check_boundaries.py` holds the last column where it can be checked by reading the code: the pure domain, the vendor side that nothing else may import or query, and the one module that may read the clock.

## Decisions and what each one costs

| Decision | What it buys | What it costs |
| --- | --- | --- |
| [Three processes in one container](decisions/2026-11-28-01-three-processes-in-one-container.md) | One thing to deploy and to pay for. The container is whole or gone | One stopped process restarts all three, a few seconds of web traffic for a worker fault |
| [Vendors are reached inside the container](decisions/2026-11-28-02-vendors-are-reached-inside-the-container.md) | Pulls do not depend on the proxy of the host | That path is only exercised by the outside monitor |
| [Deploy only after every check](decisions/2026-11-28-03-deploy-only-after-every-check.md) | Nothing reaches the live address that did not start from an empty database and pass a browser | A deploy, and so a fix or a rollback, starts about seventeen minutes after the merge |
| [How often the invariant runs](decisions/2026-11-28-04-how-often-the-invariant-runs.md) | 200 random fault schedules on every pull request without slowing main | Two merges in a row meet on main with only 50. The nightly 2000 is the answer |
| [The host generates three secrets](decisions/2026-11-28-05-the-host-generates-three-secrets.md) | Fewer values typed by hand, none passing through a chat | A service made again from the blueprint gets new values, and integrations need a reconnect |
| [A connection budget](decisions/2026-11-28-06-a-connection-budget.md) | Two containers fit into the 15 sessions of the database plan during a deploy | Under load a request can get a 503 and is tried again |
| [httpx2 as the client](decisions/2026-11-28-07-httpx2.md) | One client for production and for tests without a socket | A younger package, kept behind one class |
| [TypeScript stays on 6.0](decisions/2026-11-28-08-typescript-stays-on-6.md) | The linter keeps working | A pin that has to be lifted by hand |
| [One series color moved](decisions/2026-11-28-09-one-series-color-moved.md) | Every pair of chart colors can be told apart with color blindness | A small difference from the first design |
| [An estimate is offered, never added](decisions/2026-11-28-10-an-estimate-is-offered-never-added.md) | A total means verified, always | An estimate that is copied out of the page loses its label |
| [What fails a build and what warns](decisions/2026-11-28-11-what-fails-a-build-and-what-warns.md) | A new advisory never blocks its own fix | A warning can be ignored |
| [A page outside the role](decisions/2026-11-28-12-a-page-outside-the-role.md) | A person never sees a page full of refusals, or an empty list that reads as all clear | The guard in the interface can drift from the matrix. The service still refuses |
| [Account incidents](decisions/2026-11-28-13-account-incidents.md) | No incident is opened and forgotten: one owner, a date for the next look, a timeline that cannot be rewritten | Two managers can move the same incident in the same minute. The second move is checked against what the first one left |
| [A number that leaves takes its status](decisions/2026-11-28-14-a-number-that-leaves-takes-its-status.md) | A copied number still says whether it is verified | The read back compares the sheet with what was written, not with the database. A figure restated in between is not reported as a difference |
| [A model reads and writes a note, and never acts](decisions/2026-11-28-15-a-model-reads-and-writes-a-note-and-never-acts.md) | A wrong answer from the model cannot change anything, and a missing model changes nothing | A person has to approve every action, and a true fact is sometimes taken out because its value moved |
