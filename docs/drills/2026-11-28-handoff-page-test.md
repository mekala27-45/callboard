# The handoff page, read by someone new

Date: 28 November 2026, 19:47 to 20:22 Eastern.

## The test

`docs/HANDOFF.md` claims that a person can keep the system running from that page alone. The only way to know is to hand it to someone who knows nothing else.

The reader was a fresh session of an AI coding assistant that had seen nothing of this project. It got the page, a fresh clone, and two tasks: start the system from an empty database, and clear one alert. It was told to read only that page first, to fix nothing, and to report every place where the page failed it, small ones included.

The machine made it harder on purpose. Port 8000 was taken by another program. The Postgres wanted a host, a user and a password. Other databases on the same server belonged to someone else.

## Result

Both tasks worked. No step was impossible from the page. The reader needed two other files: `.env.example`, which the page tells it to open, and one line of `docs/environments.md`.

| Measured | Value |
| --- | --- |
| First answer of the service after the start | 15.1 seconds |
| First load of ninety days of history | 8 minutes 53 seconds |
| Integration says Needs reconnect after Run now | 15.3 seconds, twice |
| Alert on the page after Run now | 45.9 and 45.4 seconds |
| Alert gone after Reconnect | 69.1 seconds at the longest |
| Log lines of the run, errors among them | 11,039 lines, 0 errors |

The reader ran the five steps of Clear an alert three times: once during the first load, once on the idle system, and once slowly. Three alerts opened and all three resolved themselves.

## What it found on the page

Twenty four points. Every one led to a change.

| # | What happened | What the page says now |
| --- | --- | --- |
| 1 | The page promised a section about this test at its end. There was none | The section is there |
| 2 | The page under test was on a branch. The address in the clone line served an older main without it | Nothing to change in the text. The page is on main with this record |
| 3 | The restore script has a third result that the page did not name: the restore was not tried | Restore names all three results and what the third one means |
| 4 | The page pointed to a rollback record that did not exist yet | The record exists and the page names its file |
| 5 | `createdb callboard_dev` failed: the Postgres wanted a host, a user and a password. The name was also taken | The page shows the form with host and user, and says to pick another name when it is taken |
| 6 | The page did not show the form of the database address | It does, and says the user and the password are your own |
| 7 | The sentence about another port stood after the start command | It stands before it, and says nothing else needs to change |
| 8 | The page did not say what a good start looks like or how to stop | It names the log line and Ctrl+C |
| 9 | The service listened on every address, with a one press sign in as admin | The example file sets the address to this machine, and the page says why |
| 10 | The first load took almost nine minutes, not eight, and the page named no sign of its end | Nine minutes, and the banner and the link clicks as the sign |
| 11 | The page said figures say not verified. The screen says Cannot confirm and no data | The page uses the words of the screen |
| 12 | Clear an alert did not say on which system | On your own machine |
| 13 | A drill during the first load did not go as written. The load ran into the fault first | After the first load is done |
| 14 | The page did not say that the fault ends by itself after five minutes. A slow reader found nothing to clear | Both steps say so |
| 15 | Within a few seconds was 15 seconds. The schedule row said Failed and the page did not say that this is expected | About 15 seconds, and the row says Failed |
| 16 | Within a minute was 46 seconds, and can be 90 | A minute and a half |
| 17 | The alert has buttons. Resolve by hand would have spoiled the last step | Press nothing on the alert |
| 18 | The alert was gone after 69 seconds, not within a minute. The page did not say where to see that nobody closed it | A minute and a half, and where it says Cleared by itself |
| 19 | The drill card asks for a record. The page did not say whether to make one | One sentence at the end of the steps |
| 20 | The page shortened the name of the restore drill | The full name |
| 21 | For the tests the page sent the reader to the README, which does not say which database they use | The commands are on the page, with the warning that the tests empty their database |
| 22 | Who owns what was too simple: finance and the admin own rules too | The three groups of owners, with the count of rules |
| 23 | The page asked for Python 3.12 or newer. The project pins 3.13 | uv fetches 3.13 |
| 24 | Alerts are at the top was not exact on a wide screen | A card at the top, on the right on a wide screen |

## What it found in the product

Four things that were wrong in the software and not on the page. All four are fixed.

- **A run in flight was shown as failed.** During the first load three runs said failed, the run did not finish, for a moment. All three ended well. A run row is opened as failed so that a crash leaves a true record. The Systems page now shows it as running while a worker holds the job.
- **A resolved alert still offered Approve.** The note of an alert that had cleared itself kept its buttons. The service now refuses to approve an action for a resolved alert, and the console says that the alert resolved before anyone answered.
- **A run said GiveUp: youtube is needs reconnect.** The page now shows the sentence alone: YouTube needs to be reconnected. The first fix took the name out of what is stored and broke something else. An hour later it was moved to where the page is built. `docs/incidents/2026-11-28-a-fix-took-the-kind-of-an-error-from-the-model.md` has it.
- **A local run listened on every address.** `HOST` now chooses the address, and the example file for local work sets it to this machine.

## What it confirmed

- `PORT` alone moved everything. Web, worker and emitter used the new port, and no call went to the taken one.
- A drill in the middle of the first load lost nothing. After the reconnect all 5,559 YouTube posts were there.
- The reader saw a merge at 20:12:41 reach the live site by 20:18:39. That was faster than the page says, for a reason the reader could not see. A setting was saved on the host in those minutes, and a save deploys the newest commit of main without waiting for the checks. The page now says that too.

## Not tested

- A start on a port that is taken, and a second start beside a running one.
- The pages at phone width.
- The page after its changes. The reader tested the first version. The changed page has not been read by someone new, and the next person who is new should be asked to do it.
