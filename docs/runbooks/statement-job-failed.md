# The statement job failed

## What it means

Once a day a browser job signs in to the partner portal of the subscription platform, downloads the newest statement, checks its trailer line and hands the file to the console. It runs in GitHub Actions, in the workflow named statement. This alert means its last run did not hand in a file, or that it has not reported for more than 26 hours.

Nothing wrong was stored. The job hands in a file only when the row count and the checksum in its trailer match its lines, and the console checks the same again. The pipeline also pulls the statement through the interface of the vendor, so on most days the revenue is verified without this job.

## Check first

1. The alert says at which step the job stopped: sign in, find the statement, download, check or upload.
2. Open the last run of the statement workflow on GitHub. When a run fails it keeps two files: a screenshot of the page as the job saw it, and a trace that can be opened with `playwright show-trace trace.zip`.
3. Compare the screenshot with the portal. The job finds every control by its role and its label: the fields Login and Password, the button Sign in, and a link named Download the statement for a day.

## Fix

- It stopped at sign in, or at find the statement: the page changed. Change the labels in `scripts/statement_job.py` to the ones the page has now, run the workflow by hand, and merge the change when it passes.
- It stopped at check: the file arrived without its trailer or with fewer rows than the trailer says. The download was cut off. Run the workflow again by hand. If it happens twice, the vendor is publishing a broken file: say so to the vendor, and rely on the statement the pipeline pulls.
- It stopped at upload: the console refused the file or could not be reached. Read the message in the run log. A refusal names what was wrong with the file.
- There was no report for a day: the schedule of the workflow did not fire, or the workflow is switched off. Start it by hand.

## Verify

- The run ends with the line: handed in, with the day and the number of rows.
- This alert resolves by itself within a minute of a good report.
- Systems page: the statement of that day is there.

## Escalate

To the backup owner if the page changed in a way the job cannot follow, such as a second sign in step or a puzzle to solve. The job is not to work around either one. Then the statement comes from the interface of the vendor only, until the vendor offers another way.
