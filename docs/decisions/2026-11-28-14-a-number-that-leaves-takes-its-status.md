# A number that leaves the console takes its status with it

Date: 28 November 2026

## Context

People copy numbers out of a console into a sheet, and from the sheet into a message. The status of a number is lost at the first copy unless it travels in the next cell. The agency also keeps a spreadsheet that people open every day, and a sheet can be edited by hand.

## Options

1. Export values only and put the caveats in a note at the top. Short, and the first sort or filter separates the note from the rows.
2. Export one status column beside each value column, and a second sheet that says where each column comes from.
3. Leave unverified values out of the file. Then a missing cell and a zero look the same.

## Decision

- Option 2. A value counts verified cells only, as it does on the page, and the cell beside it says verified, or how many cells were left out and why.
- The provenance sheet holds the period, the time zone of the days, who made the file and when, the filters, and one row per column: definition, unit, gross or net, sources, the newest pull and the cell counts by status.
- A CSV file holds one sheet, so its provenance is a second download. The file name carries the period.
- Money is written as a decimal number of dollars made from integer cents, never from a float.
- The agency sheet is written every hour, the roll up and one tab per platform, and the top row of each tab states the source, the period, the time zone, the time written and the cell counts by status.
- Half an hour later a second job reads the sheet back and compares every cell with what was written. A difference opens an alert that names the tab and the cell. The next write clears it, because the sheet then holds what was written again.
- The sheet has an interface with two methods. The file backend writes a workbook and is the one that tests and this deployment use.
- An export is written to the audit log with its period, its filters and its format.

## Risk

The comparison is against what the sync wrote, not against the database at the time of reading. A figure that is restated between the write and the read back is not a difference. That is on purpose: the question the read back answers is whether someone or something changed the sheet.

A number kept as text in a cell and the same number read back as a number are the same value. The first version of the comparison called them different and reported differences in a sheet nobody had touched.
