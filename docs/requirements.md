# Requirements

How three sentences became a list that can be built and tested.

## The ask

Three sentences, the way an operations lead might say them at the end of a long week:

1. We miss posts and find out days later.
2. I never know whether the numbers on the sheet are right.
3. When a report breaks, one person can fix it.

That is the whole brief. The agency in this repository is fictional, so nobody could answer the questions these sentences raise. Each question is written down below with the assumption that was made for it. A real team would correct the assumptions one by one, and most of them are a single value in the code.

## Sentence one: we miss posts and find out days later

### Questions

- What is a post that should have gone out? Is there a plan per account, per format, per day?
- Whose day is it? Creators live in several time zones. The team works in one.
- Who has to know today, and who is expected to act?
- When the platform cannot be read, is that a missed post?
- How late is too late to find out?

### Assumptions

- Every account has a posting plan: so many posts per day, by format. A plan can change, and the plan of a day is the newest one that started on or before it.
- A day is the agency day in America/New_York, for every creator. One board for one team needs one clock.
- Each account has one operator who posts and one backup. An account manager sees their own creators, an operator their own accounts, the operations manager everything.
- Not knowing is its own answer. When the posting data does not cover a day, the board says that it cannot confirm. It never says missed, because missed puts a name next to a failure.
- Posts are read every ten minutes. After thirty minutes without a good read the list of today is no longer trusted, and an alert opens.
- A day with nobody to post is a problem before it happens. Marking someone out shows which accounts are left without cover.

## Sentence two: I never know whether the numbers on the sheet are right

### Questions

- Right compared with what? Is there one source that settles an argument?
- Which numbers? Revenue, clicks, followers, views?
- Gross or net? Before or after refunds? In whose time zone does a day end?
- What should the sheet show while the answer is not known yet?
- What happens when a number changes after it was reported?
- Who edits the sheet by hand, and should the system write over that?

### Assumptions

- Revenue has a controlling source: the daily statement of the subscription platform, due by 4 AM the next day. During the day the same events arrive one by one, at least once, sometimes twice, sometimes late, in any order.
- Clicks have one too: the count of the link service per account and day.
- Followers and views have none. The platform is the only source, so the only honest check is how fresh the number is.
- A number that is not verified says so, with the reason, and stays out of every total. The total says how many cells it leaves out.
- Gross is what fans paid, with refunds and chargebacks taken off. Net is gross less the fee of the platform, 20 percent, taken per event.
- A number that changes after its day has settled is marked as restated. It is not quietly replaced.
- The sheet belongs to the people who read it. The system writes it, reads it back, and reports a hand edit as a difference. A number that leaves the console takes its status with it.

## Sentence three: when a report breaks, one person can fix it

### Questions

- Which report? What does it do today, and where does it run?
- What breaks: the vendor, the script, or the machine it runs on?
- How does anyone learn that it broke?
- What would a second person need to fix it without asking the first?

### Assumptions

- The report is a script on one laptop that reads a file from the vendor every morning and writes a summary. `legacy/` holds a stand in for it, with the defects such a script tends to have.
- Nobody learns that it broke until someone misses the file. So every failure the new system can have gets an alert with an owner, a backup and a page that says what to do.
- A second person needs four things: to see the state of every part, to know who owns it, a page to follow, and practice. Practice means breaking it on purpose.
- The old report cannot stop on the day the new one starts. Both run side by side until every difference is explained.

## What came out

| Need | What the system does | Where it is checked |
| --- | --- | --- |
| Know today whether the posts went out | Today shows done, due, missed or cannot confirm for every account and format, with the operator beside it | `tests/unit/test_cadence.py`, `tests/e2e/test_board.py` |
| Never blame a person on stale data | Missed is said only when the posting data covers the whole day | `tests/unit/test_cadence.py` |
| See a gap in cover before the day | Accounts shows who covers on a chosen day and which accounts have nobody | `tests/integration/test_accounts_api.py`, `tests/e2e/test_coverage.py` |
| Every number says what it is | A figure carries source, period, time zone, gross or net, pull time and status. It cannot be built without them | `tests/property/test_invariant.py` |
| A total does not hide what it does not know | Totals add verified cells only and say how many they leave out | `tests/property/test_invariant.py`, `tests/integration/test_dictionary_sql.py` |
| The same event twice changes nothing | A delivery is stored once by its id, and an event once by its id, in any order | `tests/integration/test_inbox.py`, `tests/property/test_invariant.py` |
| A difference is repaired or raised | A break opens, a redelivery is asked for, and an alert opens when the break outlives its grace period | `tests/contract/test_connectors_under_faults.py`, `tests/integration/test_alerts.py` |
| The sheet can be trusted as far as it says | Every value has a status beside it, the file has a provenance sheet, and the sheet is read back and compared | `tests/integration/test_reports.py` |
| A failure reaches a person | Thirteen alert rules, each with an owner, a backup and a runbook. An alert resolves itself when its cause is gone | `tests/integration/test_alerts.py` |
| A second person can fix it | Systems shows every part with its next action. Six drills break things on purpose and record who did them. A handoff page was tested by a new reader | `tests/integration/test_drills_api.py`, `docs/HANDOFF.md` |
| The old report is replaced without a gap | Ninety days of both side by side, every difference explained to the cent, the old rows moved with a checksum, the old file kept for two weeks | `tests/legacy/`, `tests/integration/test_legacy_cutover.py`, `docs/migration.md` |

## What was not asked and not built

Scheduling posts, writing content, paying creators and talking to fans are other jobs. The console reads and reports. It posts nothing to any platform.

The end of the README lists what was planned and cut.

## Questions a real team should answer first

- Is 4 AM the right deadline for the statement, and twenty minutes the right time to let a redelivery settle?
- Is thirty minutes the right age at which posting data stops being trusted?
- Who may approve an action that the first note on an alert proposes? Today the operations manager and the admin.
- Does the sheet stay the place people read, or does the console replace it?
