# Operator guide

For the people who use Callboard every day. No engineering knowledge is needed for anything on this page.

## What the console is for

Callboard answers three questions. Did the posts go out today? Can I rely on this number? Is something broken, and whose turn is it?

It only reads and reports. It never posts to a platform and never changes a number to make it fit.

## The lamps

Every status has a shape and a word, so it reads the same on a gray printout and for someone who does not see colors well.

| Shape | Word on a number | What it means |
| --- | --- | --- |
| Full disc | Verified | The number agrees with its controlling source. You can repeat it |
| Ring | Unverified | Not checked yet, or the day is still settling. Wait, and do not quote it as final |
| Diamond | Mismatch | It was checked and it does not add up. Someone is on it, or should be |
| Half disc | Stale | The last pull is too old. The real value may have moved |

The same four shapes are used for everything else.

| Where | Disc | Ring | Diamond | Half disc |
| --- | --- | --- | --- | --- |
| Posts on Today | Done | Due | Missed | Cannot confirm |
| An integration on Systems | OK | Degraded, Asked to wait | Needs reconnect | Paused |
| A job or a run | OK | Deferred | Failed, Dead | |
| An alert | Resolved | Acknowledged | Open | |

Two of these words carry a promise.

- **Missed** is only said when the posting data covers the whole day. It is safe to act on.
- **Cannot confirm** means the console does not know. The platform could not be read, or the data is too old. Nobody is blamed for a post on this word. Check the account by hand if it matters today.

## Reading a number

Press any number. A panel opens and says where the number comes from, which days it covers and in which time zone, whether it is gross or net, when it was last pulled, and its status with one sentence of reason.

A total adds up verified numbers only. When it leaves some out, it says so: leaves out 21 of 63 cells. A cell is one number for one creator or account on one day. The switch Show estimates for what is left out, on the Portfolio page, shows what those cells would add. An estimate is never part of the total.

All days are days in New York, whatever time zone a creator lives in.

## The pages

| Page | Use it to |
| --- | --- |
| Today | See what is due, done, missed or cannot be confirmed, and the open alerts |
| Portfolio | Compare creators over a period, with totals |
| A creator | See one creator day by day, by account and by revenue type |
| Accounts | See who posts for which account, who backs them up, and who covers on a chosen day. Mark someone out |
| Health | Report trouble with an account and follow it to its end |
| Reports | Download the roll up, see the scorecards, the sheet and the reliability of the week |
| Systems | See every connection, schedule, run and dead letter, and what to do next for each |
| Alerts | See what is wrong now, read the first note, approve or decline a proposed action |
| Drills | Practice a failure and record that you did |

You see the pages your role needs. Systems and Drills are for the admin, the operations manager and the account managers. Finance also sees Alerts, because finance owns the alerts about money. An operator sees their own accounts and never sees revenue. An account manager sees their own creators. Finance sees revenue for everyone and nothing about connections.

## When an alert opens

1. Open it on the Alerts page. It names an owner and a backup. If you are the owner, press Acknowledge, so the others know you have it.
2. Read the first note. It lists what the stored values confirm, what is not known, a likely cause and one proposed action. The note says whether a model or the rules wrote it. Either way, every fact in it was checked against the database by plain code. A statement that did not pass is taken out. The note then says Needs review and lists why each one went, with what it had cited.
3. Open the runbook. Each one has the same five parts: what it means, what to check first, the fix, how to verify, when to escalate.
4. Do not close an alert to make it go away. It resolves itself when its cause is gone. Then you know the fix worked.

A proposed action never runs by itself. The operations manager or the admin approves or declines it. Five minutes after an approved action, the note says whether the alert cleared.

### The alerts, one line each

| Alert | What it means | First thing to do |
| --- | --- | --- |
| An integration needs to be reconnected | A platform refused our credentials. Pulls for it have stopped on purpose | Systems, press Reconnect on that integration |
| A job failed three times | The same piece of work keeps failing, or has given up | Systems, read the error on the run. If the vendor was down, replay the job when it is back |
| A schedule has no good run inside its window | Something that should run on a clock did not finish well | Systems, check that the scheduler is ticking, then press Run now on the schedule |
| Data is stale | Posting data for a platform is older than 30 minutes, or its social numbers are older than they may be | Systems, look at the integration of that platform. Today already says cannot confirm for its accounts |
| A reconciliation break is open past its grace period | Our events and the statement still differ after a repair was tried | Open the creator and find the day. The row that begins with Break says what differs. Press Ask the platform again. Never change a number by hand |
| The daily statement is late | The statement for yesterday was due by 4 AM and is not in | Usually wait. The pull keeps asking. Revenue for that day stays unverified until then |
| The queue is falling behind | Work has waited more than ten minutes | Systems, check that the worker is running. After an outage, let it drain |
| Dead letters are waiting | A delivery could not be trusted and was set aside whole | Systems, read the reason. The reconciliation asks the vendor again by itself. Mark the letter handled when the day verifies |
| A credential expires within seven days | Nothing is broken yet | Get a new credential from the vendor, store it on the host, press Reconnect |
| The outside monitor failed | A check from outside could not use the site, or has stopped reporting | Open the live address yourself. Then follow the runbook |
| The agency sheet differs from what was written | Someone edited the sheet, or a write stopped halfway | Systems, press Run now on sheet.sync, then on sheet.check |
| The statement job failed | The browser job that downloads the statement did not hand in a file | Read at which step it stopped. The run on GitHub kept a screenshot |
| Model spend is near the budget for today | The model has used 80 percent of its budget for the day | Usually nothing. At the budget the rules write the notes |

## What never to do

- Do not edit a number in the sheet to make it match. The console will report the edit as a difference, and the next write will put the old value back.
- Do not paste a password, a key or a token into a note, a ticket or a chat.
- Do not read cannot confirm as missed.

## Running a drill

A drill breaks one thing on purpose, on the simulated vendors, so that you have seen the failure before it happens for real. Most drills take a few minutes. The one about a late statement runs over a morning.

1. Open the Drills page and pick a drill. It says what it teaches and lists three things: Do, Look for, Recover.
2. An admin presses Start the fault. Everyone else can follow along.
3. Follow the steps under Do. Compare what you see with the list under Look for.
4. Follow the steps under Recover, with the runbook open.
5. Fill in Minutes it took and What you saw, and record the drill. Your name and the date now stand under the drill.

| Drill | What it teaches |
| --- | --- |
| A vendor refuses our token | What a broken integration looks like on every page, and how to bring it back |
| The same delivery arrives again and again | That a repeated delivery changes nothing, and where to see that it happened |
| The statement is late | That revenue without its statement is shown as not verified, never as fact |
| The portal of a vendor changes overnight | How the browser job fails when a page is redesigned, and what it leaves behind |
| Roll a release back | How long it takes to get the last good version live again |
| Restore the database from a backup | That the nightly backup can be read back, and how long that takes |

The last two are done by whoever releases the software. A workflow runs the restore every week and records the result on the same page.

A drill that nobody has recorded for a few months is worth doing again. People change, and so do pages.
