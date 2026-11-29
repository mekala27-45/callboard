# From a script one person ran to a job the team can read

This is the story of one migration, in the order it was done. The thing migrated away from is in `legacy/`. It is a stand in, written for this project, and its own README says so. Everything after that is real: the tests ran, the numbers below came out of the scripts named beside them, on 28 November 2026, over the ninety simulated days this system had loaded.

## What there was

Every morning one person downloaded the statement of the day before from the portal of the subscription platform, ran `morning_report.py` on it, and pasted `morning_report.csv` into a sheet. The script kept its history in `agency.db`, a SQLite file beside it. A small page showed the same table on the machine it ran on.

Nobody else could run it, and nobody knew what it did with a row it could not read.

## Step 1. Pin what it does, before changing anything

`tests/legacy/test_morning_report.py` runs the script on a fixed statement of eight rows and pins what comes out, to the character. The tests do not say what the script should do. They say what it does.

Three things it does are kept or changed on purpose:

- It prints the sales of one day per creator and writes the same table to a file.
- Its total is sales. Refunds and chargebacks are loaded and are not taken off.
- It keeps every row, with dollars as floating point numbers.

## Step 2. The defects

Each one is reproduced by a test in the same file, on the same eight rows.

| Defect | What the test shows | The number it moves |
| --- | --- | --- |
| A sale is filed under the local day of the machine, not the day of the statement | On a laptop in Pacific time, a sale at ten past midnight in New York lands on the day before, whose report was already printed | 19.99 of 87.97 in sales is missing from the report of the day, and never appears in any report |
| Dollars are added as floating point and cut back to cents | 10.00 and 24.99 print as 34.98 | A creator line is one cent low |
| The total is added separately from the lines | Three lines that add up to 87.96 under a total of 87.97 | The page does not agree with itself, and nothing says which number is wrong |
| Nothing stops a second run | Run twice, the day reads 135.95 instead of 67.97 | The sales of the day double, and stay doubled in the file |
| A row it cannot read is skipped without a word | A tip of 12.50 in the wrong format is dropped, and the script still says it loaded 8 rows | The sale is missing and the count hides it |
| A file that was cut off is loaded as if it were whole | Five of eight rows, no trailer line, no complaint | 62.98 where the whole file gives 67.97 |
| The source holds the download path of one machine and a place to paste a token. The page starts a debug server | Read from the source | No number. It is why only one person could run it, and why it should not have been on a network |

The new pipeline refuses the last two files and says why. Two tests in the same file show that: the cut off file is refused for its missing trailer, and the file with the bad row is refused as a shape it does not know.

## Step 3. Both, over the same ninety days

`scripts/legacy_shadow.py` fetches each statement from the vendor the way the pipeline does, hands it to the legacy script day after day, the way it would have been run each morning, and compares the total the script printed with the verified gross revenue of the pipeline for that day. It then recomputes each day from the lines of its statement, in integer cents, and splits the difference into its causes. The per day table is `docs/migration/shadow-days.csv` and the summary is `docs/migration/shadow-summary.json`.

30 August to 27 November 2026, ninety days, 32,878 statement rows, laptop in Pacific time:

| | Days | US dollars |
| --- | ---: | ---: |
| What the legacy report printed, added up | 90 | 543,597.95 |
| Verified gross revenue in the pipeline | 90 | 551,633.05 |
| Difference | 90 of 90 differ | -8,035.10 |
| Legacy defect: sales filed under the day before | 90 | -11,171.36 |
| Legacy defect: a cent lost in the printed total | 53 | -0.53 |
| Change of definition: refunds and chargebacks not taken off | 83 | +3,136.79 |
| New defect: anything left over | 0 | 0.00 |

The three causes add up to the difference on every one of the ninety days, to the cent. The script stops with an error if they do not.

How to read it:

- **The day boundary is the large one.** Every day, the sales of the first three hours of the New York day were filed under the day before, after that day's report had been printed. They are in the SQLite file and in no morning report. That is 11,171.36 dollars in sales that nobody was shown.
- **The lost cent is small and everywhere.** The printed total was one cent low on 53 of 90 days. Of 1,905 creator lines, 157 were one cent low.
- **Refunds are a decision, not a bug.** The old total was sales. The new figure is what fans paid less what went back. Someone who compares the two has to know that the new one is lower by the refunds, 3,136.79 dollars over these days.
- **Nothing is left over.** The pipeline holds what the statements hold.

Not run: the same comparison with the laptop in New York time. The fixture test shows that the day boundary difference goes away there. The two other lines do not depend on the zone.

## Step 4. Move the history

`scripts/legacy_backfill.py` moves the rows of `agency.db` into the table `legacy_sales`, as they were, with the day the old script filed each one under. Floating point dollars become integer cents, and the script stops if any amount does not turn back into the number the SQLite file holds. The move counts only when the row count and a checksum over every row are the same on both sides.

Run on the SQLite file that the ninety days of step 3 left behind:

| | |
| --- | --- |
| Rows in the SQLite file | 32,878 |
| Rows in Postgres after the move | 32,878 |
| Checksum, both sides | `da397ec0...afa97bb` |
| Sum of every row | 551,633.05 dollars, the verified gross revenue of the pipeline for the same days |
| Days in the file | 29 August to 27 November 2026 |
| Events stored more than once | 0 |

The first day in the file is 29 August, one day before the first statement. That is the day boundary defect again: the early sales of 30 August were filed under the 29th.

Nothing computes a figure from `legacy_sales`. It is the record of what the old report was made from.

## Step 5. Cutover

The pipeline owns the report since 28 November 2026.

- The numbers are on the Portfolio page and in the exports, each with its status.
- The job `legacy.morning_report` writes `morning_report.csv` every morning at 7:30 New York time, in the old shape: the same four columns and the same meaning of total. Things that read the file keep working. It can be downloaded on the Reports page.
- The old shape is written until 12 December 2026, two weeks. After that the job writes nothing, and the roll up export is the file to use.

Three things are different under the same shape, and whoever reads the file should be told:

1. A day is the agency day, in New York time. The early sales of a day are in that day.
2. The cents are right. A line can be one cent higher than the old script would have printed.
3. The file is written only for a day whose revenue is verified against its statement. On a morning when the statement is late there is no new file, the job waits, and the Systems page says why. The old script would have printed whatever it had.

### How to switch back

The old script and its SQLite file were not touched. To go back:

1. Switch the new job off: `UPDATE app.schedules SET enabled = false WHERE name = 'legacy.morning_report';`
2. Download the statement of the day from the portal and run `python morning_report.py <file>` as before.

Rows loaded by the old script after the backfill are not in `legacy_sales`. Run the backfill again after switching forward again. It adds only the rows it does not have.

## What was not done

- No real downstream reader of the file exists in this project, so the claim that nothing breaks rests on the shape being the same, which a test pins.
- The legacy page was started once by hand and answered with the table. No test runs it, because nothing else here installs Flask.
