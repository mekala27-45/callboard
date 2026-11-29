# The model does not answer

This page is not tied to an alert rule of its own. The sign is on the pages: new notes say they were written from the rules, because the model did not answer. The model ledger on the Reports page shows the failed calls.

## What it means

Calls to the model fail or time out. Nothing depends on them. A note is written from the rules in the same minute: stored values as facts, the runbook for the meaning, a fixed action per kind of alert. People lose the reading of logs that the model adds. They lose nothing they need to act.

## Check first

Reports page, the section on the model. The column Ended says what happened to each call.

| Ended | Meaning |
| --- | --- |
| Timeout, unreachable, provider error | The provider is slow or down. Each call was tried three times. |
| Rate limited | Too many calls in a short time. |
| Key refused | The key was deleted, expired, or the account has no credit. |
| Request refused | The provider does not accept the shape of the request. That is ours to fix. |
| Unreadable answer | The provider answered with something that is not the agreed shape. Ours to look at if it repeats. |
| Redaction refused | A request still held something the model must not see, and was not sent. That is ours to fix, and it is the guard working. |

## Fix

- **The provider is down or slow.** Nothing. The rules write the notes, and the model is used again when it answers.
- **Rate limited.** Look for an alert that opens and resolves again and again. Fix its cause.
- **Key refused.** Check the key and the credit in the console of the provider. The key made for this deployment was given 30 days. Set a new one in the host settings and deploy.
- **Request refused.** The request is built in `callboard/ai/provider.py`. Compare it with the reference of the provider. The tests replay written answers and do not call out, so this fault can only be seen live.
- **Redaction refused.** The log line `ai.request_refused` says what kind of thing was found: a name, an email, a handle or a secret. A tool is handing something over that it should not. Fix the tool in `callboard/ai/evidence.py`, with a test.

## Verify

- The next note says it was written by the model.
- The ledger shows a call that ended ok, with its tokens and its cost.

## Escalate

To the backup owner when notes are written from the rules for more than a day and nobody knows why.
