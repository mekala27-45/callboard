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

**Found on the way and fixed in this version**

- The first note the model wrote on the live site was cut off at its length limit and was still shown as a note. A cut off answer is now refused, the rules write the note, and the note says why.
- The agency sheet could be read back while it was being written. The two jobs now run one at a time.
- A run that was still going on was shown as failed. It says running now.
- A note still offered Approve after its alert had resolved.
- A backup made with newer client tools than the server could not have been read back. The scripts insist on tools of the server version.
- A failed run of the statement job did not keep its screenshot and its trace on GitHub. A pipe hid the failure from the step that uploads them. The nightly backup had the same pipe, and a backup that failed would have been a green run. It ends red now.
- A note for a failed statement job could not name the step that failed. The model is now given the title of the alert, as a line it may read and may not cite.
- The reason a statement was taken out of a note now says what the statement had cited.
- A fix for the page took the kind of an error away from the model for an hour. No note carried a wrong kind. The stored form is back, and the page takes the name off.

**Known problems**

- The scheduled workflows of the code host are best effort. On the first day the first scheduled run of the outside monitor came five hours after the workflow reached main, and later slots were skipped. The console opens an alert when the monitor has been silent for 45 minutes. `docs/incidents/` has the note.
- The nightly backup has no alert in the console. A backup that fails is a red run on the code host. A backup that never starts shows nowhere until the weekly restore finds nothing to read.
- Nothing was measured under load.

## 0.1.0, 28 November 2026

The first phase.

- **Today**: what is due, what is done, what was missed, and what cannot be confirmed because its data is stale. Stale data never says missed.
- **Portfolio** and **Creator**: every number with its source, period, time zone, gross or net, when it was pulled, and whether it is verified. A total leaves unverified cells out and says how many.
- **Systems**: every integration with a lamp and the next action, schedules, runs, dead letters, the audit log.
- **Alerts**: ten rules, each with an owner, a backup and a runbook. An alert resolves itself when its condition clears.
- **Chaos**: eleven fault switches on the simulated vendors, and one button for a full drill.
- Five demo roles that sign in with one press. Every access decision is made by the service.
- A deploy after every merge whose checks passed, a smoke test, and an outside monitor.
