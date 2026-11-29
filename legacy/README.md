# The morning report (legacy stand in)

This folder is a stand in. Nobody ran this script at a real company. It was written for this project, to be the kind of tool one person builds and runs alone, so that the project has something honest to migrate away from. `docs/migration.md` tells that migration.

It is written the way such scripts usually are, with the habits they usually have. It was committed once and is not edited afterwards, so the tests that pin its behavior keep pinning the same thing.

## What it does

Every morning someone downloads the statement of the day before from the portal of the subscription platform and runs:

```
python morning_report.py statement-2026-11-27.csv
```

The script loads the file into `agency.db`, a SQLite file beside it, prints the sales of yesterday per creator, and writes `morning_report.csv` for the sheet. Its total is sales: new subscriptions, renewals, tips, paid messages and paid posts. Refunds are not taken off.

A day can be named when the script was not run on its morning:

```
python morning_report.py statement-2026-11-27.csv 2026-11-27
```

`app.py` shows the same table in a browser on the machine it runs on. It needs Flask, which nothing else in this repository installs:

```
uv run --with flask python app.py
```

## Known about it

Nothing was known about it. That is the point. `tests/legacy/` says what it really does.
