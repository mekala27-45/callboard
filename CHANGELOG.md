# Changes

Release notes in plain words, newest first. A version is a tag on main.

## 1.0.0, 28 November 2026

The second phase. Everything in it is on the live site.

**New for people who use the console**

- **Accounts.** Who posts for which account, who backs them up, and who covers on a chosen day. Mark someone out and the page says which accounts have nobody. Reassign many accounts at once, with a handoff note.
- **Health.** Report trouble with an account: a warning, a restriction, a ban, no way in. Each incident has one owner, a date for the next follow up, and a timeline that cannot be rewritten.
- **Reports.** The roll up as a workbook or as CSV, with a status beside every value and a sheet that says where each column comes from. A weekly scorecard per account manager. A week of reliability.
- **The agency sheet.** Written every hour, read back half an hour later, and compared cell by cell. A hand edit opens an alert.
- **A first note on every alert.** What the stored values confirm, what is not known, a likely cause, and one proposed action. Nothing runs until an operations manager or an admin approves it. Five minutes after an action, the note says whether the alert cleared.
- **Drills.** Six guided drills, and a record of who completed which.
- **The morning report**, in the shape of the script it replaces, for two weeks.

**New under the surface**

- A model writes the first note when a key is set and the budget of the day is not used up. Otherwise the rules write it, and the note says which. Plain code checks every fact against the database.
- A browser job downloads the statement from the partner portal every morning, checks it, and hands it in. When the page changes it stops, keeps a screenshot and a trace, and an alert opens.
- A nightly backup, encrypted, and a weekly restore into a separate database that compares every table.
- Thirteen alert rules, each with an owner, a backup and a runbook. Five more runbooks for failures that cannot raise their own alert.
- The service refuses a database address it cannot read, and its boot log never repeats what a driver said.

**Changed**

- The navigation wraps at phone width.
- The gross revenue of the legacy morning report was sales. The figure in the console takes refunds off. `docs/migration.md` has the numbers for ninety days.

**Not in this version**

The list is at the end of the README. The largest items: the weekly readout per creator, row level security in the database, the Google backend of the sheet sync, and the serverless front door for webhooks.

**Known problems**

- The scheduled workflows of the code host had not fired by the time of this release. The outside monitor was started by hand. `docs/incidents/` has the note.
- No call to the model with a real key has been made. Until one is, the model path is tested with written answers only.
- The backup and the restore have run against a local database only. They need two repository secrets.

## 0.1.0, 28 November 2026

The first phase.

- **Today**: what is due, what is done, what was missed, and what cannot be confirmed because its data is stale. Stale data never says missed.
- **Portfolio** and **Creator**: every number with its source, period, time zone, gross or net, when it was pulled, and whether it is verified. A total leaves unverified cells out and says how many.
- **Systems**: every integration with a lamp and the next action, schedules, runs, dead letters, the audit log.
- **Alerts**: ten rules, each with an owner, a backup and a runbook. An alert resolves itself when its condition clears.
- **Chaos**: eleven fault switches on the simulated vendors, and one button for a full drill.
- Five demo roles that sign in with one press. Every access decision is made by the service.
- A deploy after every merge whose checks passed, a smoke test, and an outside monitor.
