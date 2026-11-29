# AI review log

This project was built with the help of an AI coding assistant. That is said in the README, and the commits carry the co author line. This page is the other half of that sentence: what the assistant got wrong, what caught it, and what was thrown away.

Every entry is something that happened on 28 November 2026. Times are Eastern. Where the minute was not written down, the entry says before which time it happened. Nothing here is an example.

## The checklist

Each change the assistant writes is read against these six questions before it is merged.

| Question | What is looked for |
| --- | --- |
| Is it correct? | A test that fails without the change. The failing state was seen, not only the passing one. Every number in a sentence was measured, or the sentence says it was not |
| Is it secure? | No secret in the repository, a log, a trace, a test or a message. Access is decided on the service. A signature is checked before anything is stored |
| Does it keep private things private? | No name, email, handle or typed text reaches the model or a log. A scan of the outgoing request proves it, not a reading of the code |
| Can it be kept up? | No abstraction with one user and no option nobody asked for. The owner can explain every line. A second person can run it from the written page |
| Is the licence allowed? | Every new dependency is checked against the allow list by a script that fails the build |
| What else did it change? | The whole suite, the browser tests on a fresh instance, and a look at the real page with real data. A fix is not done until the thing it broke for others is ruled out |

## What review caught

### Correctness

| Time | What the assistant wrote | What caught it | What was done |
| --- | --- | --- | --- |
| before 13:52 | A unique index that allowed one job per key, running jobs included. A reconcile that was running would have swallowed a new request for the same day | Reading the index before the queue was written | A new migration frees the key when the job starts. The first migration was not edited |
| before 13:52 | Two rules about the same deadline, one with at or after and one with after. A repair that ended in the same instant as its deadline carried no restated mark | A test on a clock that stands still | Both rules use the same comparison |
| before 13:52 | The day the system connects on waited for its grace period and would have opened breaks for events from before the connection | The property test | That day loads by id like the rest of the history |
| 16:24 | A browser test that checked that an alert was gone before the list had loaded. It passed for the wrong reason | Reading the test after its first green run | The test waits for the list |
| 16:42 | A total across five platforms that named one platform as its source. The query took the smallest source name of the group | Reading a screenshot for the README | The total names every source. One test on the service, one on the panel. This is the kind of fault the one rule exists for, and no test had it |
| 17:02 | A fix for an accessibility fault that was called done. It had been checked on a page where every number was verified, so the faulty line was never drawn | The browser tests in CI, with the history still loading | Fixed in the state that shows the fault, and the test makes that state |
| 17:02 | A check of that rule in the unit test environment. The rule did nothing there, without saying so | The test also asserted that the rule had run | The check was removed from the unit tests and made in a real browser |
| 17:55 | A read back that reported differences in a sheet nobody had touched: a number kept as text against the same number read as a number | The first run of the read back | Numbers are compared as numbers |
| 19:03 | A test that expected ten cents for a million prompt tokens. A prompt that long pays the long rate | The test failed, and the price list said the code was right | The expectation was changed, not the code |
| 19:46 | Backup scripts that passed on a machine where client and server were the same version | The first build in CI, where the client was newer. The restore stopped on a setting the server does not know | Both scripts insist on client tools of the server version and refuse in one line otherwise |
| before 20:12 | Thirteen alert rules, each with a check and a runbook. Five had no test that the alert opens | Looking for the test behind each rule while writing the requirements page | Five tests. All five checks worked as written, which nobody knew before |
| 20:17 | A reader for the answer of the model that asked for one of the five parts of a note and never looked at why the answer had ended | The first call with a real key, on the live site. The note was cut off at its length limit and was shown as a note | Six failing test cases first, then the fix. `docs/incidents/` has the note |
| 20:26 | Two jobs that read and write the state of the sheet with no lock | A red check on a pull request that only changed five cron lines. The read back had ended 27 milliseconds before the write | One lock for both, and a read back that waits for a write |

### Security and privacy

| Time | What the assistant wrote | What caught it | What was done |
| --- | --- | --- | --- |
| 18:10 | A boot step that logged what the database driver said. With a password that held an @, the driver printed the tail of the password into the host log | The first deploy | The service refuses an address it cannot read, and the boot log holds fixed words only. `docs/incidents/` has the note |
| 19:03 | A pattern for secrets that masked the word after token. Token expired became unreadable | A test on a log line | The pattern matches key and value forms only |
| 19:03 | A scan of outgoing requests that would have refused the second request of every triage. The block ids of the model look like keys | Thinking through a real answer before any test ran | The scan reads only what the service wrote, never what the model said earlier |
| before 19:44 | A browser job that recorded a trace while it typed the machine token into the portal | The browser test of the job, which opens the trace and looks | The trace stops before the password and starts again after. The test helper takes no secret, so a failing assertion cannot print one |
| 20:22 | A web process that listens on every address. In demo mode anyone on the same network signs in as admin with one press | A new reader who started the service from the handoff page | `HOST` chooses the address, and the example file for local work sets it to this machine |

### What a person sees

| Time | What the assistant wrote | What caught it | What was done |
| --- | --- | --- | --- |
| 15:35 | A share printed as 0.0 percent, two axis ticks with the same label, a number and its lamp that wrap apart on a phone, a first bundle of 890 kB | Looking at the real pages with ninety days of data | All four fixed before the push |
| 16:24 | A panel without a name, a button whose name did not hold its text, a search box outside any landmark, a table that the keyboard could not reach | axe in a real browser | All four fixed. The first fix for the table gave every frame the region role, and axe then reported duplicate landmarks. That fix was thrown away for a group |
| 16:24 | A page outside the role that drew half of itself around a refusal, and a Today page that told an operator no alert is open, although operators are sent no alerts | Signing in as an operator and looking | Such a page looks like one that does not exist, and the list is not drawn for a role that is not sent it |
| before 19:44 | A ninth navigation link that made every page scroll sideways on a phone | The sweep of every page at 390 px | The navigation wraps |
| before 20:06 | Six runbooks with tables and bold text. The console shows runbooks with a small reader that draws neither | Reading a runbook in the console instead of in an editor | Rewritten as lists. Two tests hold every runbook to what the console can draw |
| before 20:24 | A runbook that told people to press Retry repair. The button is named Ask the platform again | Writing the operator guide against the real page | A test checks that every button a runbook, the guide or the handoff page names exists in the console |
| 20:22 | A run in flight shown as failed, a resolved alert that still offered Approve, and a run that said GiveUp: youtube is needs reconnect | The same new reader | All three fixed, each with a test |
| about 21:30 | The fix for that last one. It stored the sentence without the name of the error, and the evidence for the model reads the kind of an error from that name | Reading a live note and asking how it could still say GiveUp | The stored form went back, the page takes the name off, and one test holds both readers together. There is an incident note |
| 21:44 | A workflow that pipes the statement script into tee. The step that keeps the screenshot and the trace of a failed run could never run. The nightly backup had the same pipe, and a failed backup would have been a green run | The first live drill of the failure path | pipefail in both, a failed backup ends red, and a test reads every workflow for that pipe |

### Things that were said and were not so

| Time | What the assistant wrote | What caught it | What was done |
| --- | --- | --- | --- |
| 14:37 | Three migration headers with a creation time typed by hand, later than the commit that added the file | Comparing the headers with the history | Set to the commit times |
| 15:35 | A pull request text that said 239 service tests. The count was 237 | Counting | Corrected within the minute |
| step 12 | A decision record with a count of differences that had not been measured | Rereading the record | The number was removed |
| after 19:03 | A pull request text that said a note was written four seconds later. Nobody had timed it | Rereading the text | Reworded to what was seen |
| before 20:12 | A data dictionary that said one sandbox creator. There are two. It also said an owner of a rule can be changed without a release. Boot writes the rules from the code | Asking the database and reading the boot step | Both sentences corrected |
| before 21:50 | A draft of an incident note that said nobody had written down that two releases overlap after a deploy. The environments page has said it since the first phase | Opening that page to add it | The note now says what was new: it was seen on the live system and measured once |
| 22:45 | A drill record that said a drill had been run three times this evening. The alert list of the live site says four | Counting the alerts | Corrected in the next commit |
| 22:38 | A data dictionary that said the connector renews an access token before it runs out, and that the last success of a vendor is the last call that worked. For a vendor that is asked once a day neither is so | A fact the model had written on a live note, read against the code | Three lines corrected. The limit behind them is in the README |
| 22:35 | A guess, marked as one in a pull request, that the statements the check takes out had cited runbook text | The reason for a removed statement, which now says what was cited. Twice it was a line, not runbook text | The rule for the model already named both. The guess is recorded here as not shown |
| 20:13 | A guess, written into a pull request, that GitHub had started no scheduled run because every change was merged with a tool token | GitHub itself. It lists the owner as the actor of every run, and at 20:26 it started the first scheduled run with nothing changed | The pull request was closed unmerged, with a comment that says the guess was wrong |

## What was rejected, and why

- **Editing a released migration** to fix the index. A new migration costs one more file and keeps every database on the same history.
- **Tolerating errors in the restore** so that the backup test would pass with mismatched tools. A restore check that ignores errors checks nothing.
- **Skipping the backup test in CI** when the versions differ. A test that skips where it would fail is not a test.
- **Raising the length limit of an answer and nothing else** after the note was cut off. The next longer note would have been cut off the same way. The answer is now refused when it was cut, whatever the limit is.
- **A third guess** when the host did not accept the blueprint file. The file was checked against the published schema, found valid, and left alone. The next attempt went through.

## What this log cannot show

Three fixes of 20:41 were written before their tests, not after. Each test was then read against the old code to see that it would have failed. That is weaker than watching it fail. One of the three is the fix that took the kind of an error away from the model. Its test checked what the fix was for and nothing else.

The failure path of a workflow only runs on the host of the repository. Until 21:40 no run of the statement job had failed, so nothing had ever taken that path. The rule test that now reads the workflows catches one pattern. It does not run them.

The reviews above happened in the same sessions in which the code was written, by running it, reading its output and looking at its pages. That finds faults of behavior. It is not a second person. The owner reads every line before it counts as his.
