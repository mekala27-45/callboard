# The first note the model wrote was cut off, and was shown as a note

Date: 28 November 2026. Times are Eastern.

## What happened

Until this evening the live service had no model key, and every first note on an alert was written from the rules. At 20:16 a real key was set. The next alert was the first one the model wrote a note for. The note arrived without a cause, without a risk and without an action. The console showed it as written by the model.

Nothing ran and nothing was approved. The checks that sit behind the model marked the note for review, took out two facts and refused the empty action. What they did not do is say what had happened: the answer of the model had been cut off at its length limit.

## Timeline

| Time | Event |
| --- | --- |
| 20:16 | The service restarts with a real model key. The smoke test passes. |
| 20:17 | A drill starts on the live site: YouTube refuses our token. The alert opens 6 seconds later. |
| 20:17 | 18 seconds after the start the alert has its first note: written by the model, needs review, four facts, two facts taken out, no cause, no risk, the action refused. |
| 20:18 | The alert resolves by itself, 70 seconds after the start. The model ledger shows four calls, all ended ok. |
| 20:19 | The fourth call used 1,200 output tokens. The limit for an answer was 1,200. |
| 20:19 to 20:23 | Six test cases are written that fail on the code as it was. Then the fix. Then they pass. |

## Confirmed facts

- The four calls cost 0.1714 cents together. The provider accepted the shape of every request.
- The fourth call was the one that hands in the note: 3,185 tokens in, 1,200 out. An answer that ends exactly at its limit was stopped by the limit.
- The stored note has four facts with their evidence, an empty list of unknowns, an empty cause, an empty risk, and the flag that its action was refused. The reason given for the action: it is not one of the six that may be proposed. An empty action is not.
- Two facts were taken out by the verifier, both with the reason that they cite something that is not a reference.
- No action waited for approval, and none ran.
- The code that reads the answer of the model required a list of facts and nothing else. It did not look at why the answer had ended.

## Unknowns

- What the two facts said that were taken out. The text of the model is not stored, on purpose. One of them may have been the fact the limit cut in half.
- Whether the model would have proposed the right action. The note ended before it got there.

## Cause

Three things together.

1. The limit of 1,200 tokens for an answer was set without a real note to measure. The answers recorded for the tests are short. A real note with six facts and their evidence is longer.
2. The code did not check why an answer ended. An answer that ran into its limit was read like a finished one.
3. The note has five required parts. The code asked for one of them. So a note that had lost its last four parts still counted as a note.

Under all three is a decision record that named the risk and guessed its shape wrong. It said the first call with a real key would happen on the live system, and expected the provider to refuse the request. The provider accepted the request. The answer was the problem.

## Fix

- An answer that ran into its length limit is no answer. The call goes into the ledger as failed, with the words cut off and with its tokens and its cost, because it was paid for. The rules then write the note, and the note says why: the answer of the model was cut off before the note was complete.
- A note needs all of its parts: at least one fact, the unknowns, a cause, a risk and an action. Without one of them the rules write the note.
- An answer has room for 3,000 tokens. By a rough count a whole note with eight facts is about 2,500. That count is not a measurement, which is the first follow up.
- The instructions to the model ask for six facts at most, each with only the references it needs.

## Proof of recovery

- Six test cases in `tests/integration/test_triage.py`: an answer cut off after its facts, a note without each one of four parts, and a note with no fact or an empty cause. All six failed before the change and pass after it.
- On the live site, after the release: the same drill again. The result is written here when it has run.

## Follow ups

- The tests of the model path use answers that were written by hand. One real answer, recorded once with its token counts, would have shown the limit. Record one and add it to the tests.
- A fact that is taken out leaves only its reason behind. For a note marked for review, a person cannot see what was removed. Decide whether the reference a removed fact cited may be kept. It is an identifier, not text.
