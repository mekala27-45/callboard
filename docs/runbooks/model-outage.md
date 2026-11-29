# The model does not answer

This page is not tied to an alert rule of its own. The sign is on the pages: new notes say they were written from the rules, because the model did not answer. The model ledger on the Reports page shows the failed calls.

## What it means

Calls to the model fail or time out. Nothing depends on them. A note is written from the rules in the same minute: stored values as facts, the runbook for the meaning, a fixed action per kind of alert. People lose the reading of logs that the model adds. They lose nothing they need to act.

## Check first

Reports page, the section named The model. The column Ended says what happened to each call.

- Timeout, Unreachable or Provider error: the provider is slow or down. Such a call is tried three times before it counts as failed.
- Rate limited: too many calls in a short time.
- Key refused: the key was deleted, has expired, or the account has no credit.
- Request refused: the provider does not accept the shape of the request. That is ours to fix.
- Unreadable answer: the provider answered with something that is not the agreed shape. Ours to look at if it repeats.
- Cut off: the answer ran into the limit on its length. The call was paid for, the rules wrote the note, and the note says so. If it repeats, the room for an answer is too small. It is `ANSWER_ROOM` in `callboard/ai/provider.py`.
- Redaction refused: a request still held something the model must not see, and was not sent. That is ours to fix, and it is the guard working.

## Fix

- The provider is down or slow: nothing. The rules write the notes, and the model is used again when it answers.
- Rate limited: look for an alert that opens and resolves again and again. Fix its cause.
- Key refused: check the key and the credit in the console of the provider. The key made for this deployment was given 30 days. Set a new one in the host settings and deploy.
- Request refused: the request is built in `callboard/ai/provider.py`. Compare it with the reference of the provider. The tests replay written answers and do not call out, so this fault can only be seen live.
- Redaction refused: the log line `ai.request_refused` says what kind of thing was found: a name, an email, a handle or a secret. A tool is handing something over that it should not. Fix the tool in `callboard/ai/evidence.py`, with a test.

## Verify

- The next note says it was written by the model.
- The ledger shows a call that ended ok, with its tokens and its cost.

## Escalate

To the backup owner when notes are written from the rules for more than a day and nobody knows why.
