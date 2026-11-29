# A model reads and writes a note, and never acts

Date: 28 November 2026

## Context

An alert opens at two in the morning. The first ten minutes of the person who picks it up go to the same questions every time: what broke, what do the last runs say, is the vendor refusing us or just slow, what does the runbook want checked first. A model can gather that and write it down. A model can also state a number that is wrong, follow an instruction that somebody planted in a log line, and spend money while nobody looks.

## Options

1. No model. The runbook is the note.
2. A model writes free text under each alert.
3. A model writes a structured note, plain code checks every fact against the database, and a person approves anything that changes something.

## Decision

Option 3, with option 1 as the floor under it.

- One module is the door to the model. It checks for a real key, checks the budget for the day, refuses a request that still holds something the model must not see, calls with a timeout and two retries, and writes the tokens and the cost of every call to a ledger.
- The budget is 50 cents a day. At the budget the model is not called again that day. An alert opens at 80 percent.
- With no key, over budget, or when the model fails, the rules write the note: stored values as facts, the runbook for the meaning, and a fixed action per kind of alert. The note says which path wrote it and why.
- The model sees identifiers, numbers, states and our own runbook text. It never sees a name, an email, a handle, a token or text a person typed. A line from a log or from a vendor is masked, and it is cut at the point where it starts to read as an instruction.
- The tools of the model only read. There are eight, and a triage takes eight calls at most.
- A fact has to cite references, such as `integration:youtube.state`, and quote their values. The verifier is plain code. It looks up every reference and compares. A number in the sentence has to come from a value the fact cites. A fact that fails is taken out and counted, and the note is marked needs review.
- A note may propose one of six actions: retry the job, replay the dead letters, ask the vendor to send again, pause the integration, ask the owner to reconnect, or nothing. Anything else is refused.
- Nothing runs on the word of the model. A person with the right role approves or declines. The approval stores who, when, the facts that were shown and a hash of the note. The worker runs the action only for an approval whose hash is the hash of the note as it stands.
- Five minutes after an action, a follow up looks at the alert and writes on the note whether its condition cleared.

## Why a reference and not a quote from a log

A quote can be checked only against the text it came from, and that text came from outside. A reference points at a value this system stores and can look up again. The check then needs no model and no judgment.

## Risk

- A value can change between the moment the model reads it and the moment the verifier looks. The fact is then taken out although it was true when it was read. That errs on the safe side, and the note says a statement was taken out.
- The check for instructions in a line is a list of patterns. It will miss a sentence that orders something in words the list does not hold. That is why it is not the only guard: the model cannot act, the actions are six, and a person approves.
- The published price of the model is written in the code. When the price changes, the ledger is wrong until the constant is changed.
- The first call with a real key happens on the live system. The tests use recorded answers. If the provider refuses the shape of the request, the note says the model did not answer and the rules write it.

## Since

Three things changed the same evening, each after the live system showed it.

- An answer of the model that was cut off at its length limit is refused, and a note needs all five of its parts. The last risk above named the first call with a real key and guessed its shape wrong. `docs/incidents/2026-11-28-the-first-note-of-the-model-was-cut-off.md` has it.
- The reason a fact was taken out now ends with what the fact cited, and the console lists the reasons.
- The model is also given the title of the alert, as a line. For an alert whose cause is not in the queue, such as a failed statement job, the title is the only place where the step that failed can be read. A line is masked and cut like a line of a log, and a fact cannot cite it.

