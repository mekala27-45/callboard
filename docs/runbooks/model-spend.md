# Model spend is near the budget for today

## What it means

Calls to the model have used 80 percent or more of the budget for today. The budget is `MODEL_DAILY_BUDGET_CENTS` on the host, 50 cents unless it was changed. At 100 percent the model is no longer called for the rest of the day, and every new triage note is written from the rules instead. Nothing stops working. The notes say which path wrote them.

A day here is the agency day, in New York time.

## Check first

1. Reports page, the model section: how many calls today, for which alerts, and what each cost.
2. Is one alert opening and resolving again and again? Each opening gets a note, and each note is a handful of calls.
3. Is a call much larger than the others? A long prompt costs five times the rate of a short one.

## Fix

- If an alert is flapping, fix its cause. Its runbook says how. That also stops the spend.
- If the day is unusually busy and the notes are worth it, raise `MODEL_DAILY_BUDGET_CENTS` on the host. That is a deploy.
- Otherwise do nothing. The rules take over at the budget and the model is used again tomorrow.

## Verify

- This alert resolves by itself when the next agency day starts.
- A note written after the budget is reached says it was written from the rules, because the budget for today is used up.

## Escalate

To the backup owner if the budget is reached on three days in a row. Then the budget or the number of alerts is wrong, and someone has to decide which.
