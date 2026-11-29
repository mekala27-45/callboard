# A fix for the page took the kind of an error away from the model

Date: 28 November 2026. Times are Eastern.

## What happened

A new reader of the handoff page saw a run that said `GiveUp: youtube is needs reconnect`. The fix stored the sentence of a job that gives up without the name of the error in front. That made the page readable. It also broke a second reader of the same column that I had not looked at.

The evidence the model is given holds the kind of an error for every run. It is taken from the first word of the stored text. With the name gone, the kind of a run that gave up was `other`. For one sentence, the one that starts with `YouTube:`, it would have been `YouTube`.

No note carried a wrong kind. The change was live for about an hour, and the one run that gave up in that time was handled by a worker of the release before it.

## Timeline

| Time | Event |
| --- | --- |
| 20:48 | The change is committed: a job that gives up stores its own sentence. |
| 21:07 | It is merged with the other fixes from the handoff test. |
| 21:24:23 | The live site reports the new release. |
| 21:25:33 | A drill makes a YouTube pull give up. The run is stored as `GiveUp: youtube refused the stored credentials.` That is the form and the sentence of the release before. |
| 21:26 | The model writes its note and cites the kind of that run as `GiveUp`. The check compares it with the stored value and keeps it. |
| About 21:30 | Reading the note I ask why it can still say `GiveUp`. The function that derives the kind answers it. |
| 21:39 | A test that fails, then the fix, both committed. |
| 21:41 | Pull request 24 is opened. |
| 22:10 | It is merged, after its five checks. |
| 22:29:17 | The live site reports the release with the fix. Its smoke test passes three seconds later. |

## Confirmed facts

- The kind of an error is the first word of the stored text when that word looks like a name. Otherwise it is `other`.
- The stored text of run 1906 starts with `GiveUp:` and says `youtube`, not `YouTube`. The new release writes `YouTube` and, at that time, no name. So the run was written by the old release, 70 seconds after `/status` first reported the new one.
- The new test failed on the code as it was, with `other` where `GiveUp` was expected.
- No other run gave up between 21:24 and 22:29, when the fix was live. The list of failed runs on the live site shows none.

## Unknowns

- How long the old release keeps working after a deploy. `docs/environments.md` says about a minute. This one measurement says at least 70 seconds. I did not read the host log for the exact time.
- Whether a wrong kind would have changed a note. The model also reads the line of the log, cut and masked, and that line said what happened.

## Cause

The column has two readers, and I changed it for one. Nothing tied the stored form to the evidence: the tests of the model path build their runs with errors of their own, always with a name in front.

The three fixes of that pull request were also written before their tests. A test written first would have asked what else reads the column. Maybe.

## Fix

- The stored form is what it was all day: the name of the kind, a colon, the message.
- The page is where the name comes off. The one model that shapes a run for the console removes `GiveUp:` and leaves every other name in place, because the kind of an unexpected error is the first thing to know about it.
- One unit test holds the three together for five stored texts: the stored form, the kind the model gets, the sentence a person reads.

## Proof of recovery

- `tests/integration/test_triage.py`: a run that gave up keeps its kind for the evidence and shows people its sentence. It failed before the fix.
- `tests/unit/test_triage_rules.py`: the five stored texts.
- On the live site, on the release of 22:29. A drill at 22:37 made two YouTube pulls give up. The run log of the console shows their sentences without a name in front: YouTube refused the stored credentials, and YouTube needs to be reconnected. The note the model wrote for that alert cites the kind of the second run as `GiveUp`, and the check kept the fact. Both readers of the column are right at the same time.
- The runs stored before 21:24 still carry the name. The page takes it off them too.

## What else this showed

`docs/environments.md` says that two releases run side by side for a minute or two after a deploy, and that both workers take jobs from the same queue in that time. This was the first time it could be seen on the live system: a job taken by the old release 70 seconds after the new one answered. Nothing went wrong because of it. The measurement is added to that page.

It is also why this fault did no harm. Had the new release taken that job, the kind in the evidence would have been `other`, the note would have cited it, and the check would have kept it, because `other` is what was stored.

## Follow ups

- Measure how long the old release keeps taking jobs after a deploy, from the host log, before the first change of the schema on the live system.
