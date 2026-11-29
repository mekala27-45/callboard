# The statement job against a changed portal

Date: 28 November 2026. Times are Eastern. Run on the live service and on GitHub.

## What was done

The vendor portal of the simulator was told to change its sign in page, the fault named portal change at strength 2. Then the statement workflow was started by hand on GitHub. It had to fail at the sign in, say so in the console, and leave a screenshot and a trace. After that the portal was put back and the workflow was started again.

Until this drill no run of that workflow had failed. The browser tests cover the script. They do not cover the workflow around it.

## Timeline

| Time | Event |
| --- | --- |
| 21:40:05 | The fault starts on the portal |
| 21:40:08 | The statement workflow is asked for |
| 21:40:56 | The job reports to the console: FAILED at the step sign in. The sign in page does not show the fields Login and Password and the button Sign in, or the portal did not accept the service login |
| 21:41:01 | The run ends green, as it always does by design |
| 21:41:04 | The alert opens: The statement job failed at the step: sign in. Medium. Owner Dana Whitlock, backup Avery Lindholm, runbook statement-job-failed |
| 21:41:10 | The fault is cleared |
| 21:41:30 | The alert has its first note, written by the model and marked for review |
| 21:41:32 | The workflow is asked for again |
| 21:42:27 | It ends: handed in, the statement of 27 November, 377 rows. The pipeline already holds this statement |
| 21:43:04 | The alert resolves by itself |

## Result

| | |
| --- | --- |
| From the start of the failing run to an open alert with an owner and a runbook | 56 seconds |
| From the good run to the alert closing by itself | 37 seconds |
| A file handed in by the failing run | none |
| Screenshot and trace of the failing run on GitHub | **not kept** |

## What was found

- **The screenshot and the trace were lost.** The script printed that it had kept `failure.png` and `trace.zip`. The step that uploads them was skipped, and the run has no artifact. The script is piped into `tee`, and a run block is started without `pipefail`, so the step saw how `tee` ended and took the failure for a success. The runbook tells the owner to open exactly these two files.
- **The nightly backup had the same pipe.** Nothing failed there. But a backup that failed would have been a green run with a warning that no file was found. Both are fixed in pull request 25, with a test that reads every workflow for that pipe. The backup now ends red when no backup was made.
- **The note of the model could not name the step.** It kept two facts, lost two that cited something that is not a reference, proposed no action, and gave its cause as not confirmed. It had looked for the failing run in the run log. The statement job runs on GitHub and leaves no run in the queue, and the evidence the model can read has no entry for it. The alert itself names the step and the reason, in its title, and the model was never shown the title. The note was honest about what it could not see, and it was no help. The six calls cost 0.2287 cents. Since the same hour the model is given the title, as a line it may read and may not cite.
- **The console side worked as written.** One failed run, one alert, the right owner, the right runbook, and nothing a person had to close by hand.

## After the fix

The same drill at 22:33, on the release of 22:29 that holds the three fixes.

| Time | Event |
| --- | --- |
| 22:33:21 | The fault starts on the portal |
| 22:33:23 | The statement workflow is asked for |
| 22:34:05 | The job reports to the console: FAILED at the step sign in |
| 22:34:08 | The run ends green. The step that keeps the screenshot and the trace ran. The artifact `statement-job` holds `failure.png` and `trace.zip` and is kept until 6 December |
| 22:35:02 | The alert opens, with the same owner, backup and runbook |
| 22:35:05 | The fault is cleared |
| 22:35:25 | The alert has its note, written by the model and marked for review |
| 22:35:27 | The workflow is asked for again |
| 22:36:08 | It ends: handed in, 377 rows, already held. The upload step was skipped, as it should be when nothing failed |
| 22:37:03 | The alert resolves by itself |

- **The screenshot shows what changed.** The fields are named Account ID and Passphrase and the button says Continue. The job looks for Login, Password and Sign in. That is the one look the runbook asks for, and now the file is there to look at.
- **The note names the step.** It says the browser job failed at the sign in step on the partner portal, that the cause is not confirmed, and that a changed login page is a likely candidate. It proposes no action. That is a note a person can start from.
- **One statement was taken out, and the reason says why.** It had cited the title line as evidence, next to three real references. The instructions tell the model that a line is never a fact. It did it anyway, and the check took the statement out. The two are meant to work in that order.
- **A fact can be true and beside the point.** The note kept a statement that the access token of the subscription platform ran out hours before the alert. The stored value is exactly that, and nothing is wrong with the token: this vendor is asked once a day, and a new token is fetched at the next request. The data dictionary said the connector renews a token before it runs out. That line is corrected.
- **The alert took longer this time.** It opened 57 seconds after the job reported. The first time it was 8 seconds. The rules are checked once a minute, so it depends on where in the minute the report lands.

## Not tested

A nightly backup that fails on GitHub. It would need a broken secret on the live repository. The two step bodies were run by hand the way the runner starts them, with a script that fails: before the change the backup step ended with 0, after it with 1.

## Since

The Drills page of the live site holds the completion under The portal of a vendor changes overnight: 4 minutes, entered at 22:45 as the demo admin. The drill A vendor refuses our token, run three times this evening, is entered there too.

