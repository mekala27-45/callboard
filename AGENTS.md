# Rules for AI coding tools in this repository

These rules apply to any assistant that reads or writes code here. Every change goes through a pull request and green CI, and the owner of the repository must be able to explain every line that is merged.

## The one rule

A number is either verified against its controlling source, or it says that it is not. Never silently wrong. If a change makes any figure appear without its status, source, period, time zone, gross or net and pull time, the change is wrong.

## Before every commit

```
uv run ruff check . && uv run ruff format --check .
uv run mypy
uv run python scripts/check_boundaries.py
uv run pytest -m "not e2e"
cd ui && pnpm lint && pnpm typecheck && pnpm test
```

If the service interface changed, regenerate the contract and commit both files:

```
uv run python scripts/export_openapi.py
cd ui && pnpm gen:api
```

If a table, a column or a metric changed, say what it means in `docs/data-dictionary.toml` and write the dictionary again. A column without a sentence fails a test.

```
uv run python scripts/data_dictionary.py
```

## Files you may not edit

- `legacy/` after its first commit. It is a stand in for an old script and stays as it was written.
- `docs/incidents/`, `docs/drills/` and the entries in `docs/ai-review-log.md`. They record real events. Add new entries only for things that happened.
- `docs/data-dictionary.md` by hand. It is written from the models and from `docs/data-dictionary.toml`.
- A migration that has been released. Write a new one. A new migration must leave the release before it working, because two releases run side by side for a minute or two during a deploy.
- `callboard/trust/` without a test that fails before the change.

## Work that is not yours

- Issues labeled `owner` are for the owner of the repository to do by hand. Do not solve them, in whole or in part, and do not push a branch that does. If asked about one, explain the code it touches and stop there.
- A page under `docs/incidents/` or `docs/drills/` that says not closed or not tested stays that way until the thing has happened. Do not close it with a guess.

## Boundaries

- Code outside `callboard/upstream` never imports it and never reads the `upstream` schema. The console talks to the simulator over HTTP, the way it would talk to a vendor.
- `callboard/domain` holds pure rules. No web, database or HTTP imports.
- Time comes from the `Clock` in the context. Never call `datetime.now()` or `time.sleep()` in application code. Only `callboard/clock.py` reads the system clock, and only `callboard/boot.py` sleeps, while it waits for the database.
- `scripts/check_boundaries.py` enforces all three. Change the rule and the script together, never the script alone.

## Data and secrets

- No secret in the repository, a log, a test fixture, a prompt or a chat. Secrets live in the host environment and in GitHub Actions secrets.
- The model never receives a name, an email, a handle, a token or free text typed by a person.
- Logs hold identifiers, never personal data.
- The agency is fictional. Do not add the name of any real agency, employer, client or creator. Every handle ends in `_demo`.

## Style

- Money is integer cents with a currency code. Times are stored in UTC. Days follow America/New_York.
- No em dashes anywhere. Plain words. Sentence case in the interface.
- No new dependency without a licence check against the allow list in `scripts/check_licences.py`.
- No stubs and no TODO comments. If something is not built, say so in the README.
