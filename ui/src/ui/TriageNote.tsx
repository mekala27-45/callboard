import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useId } from "react";

import { api } from "../api/client";
import type { TriageNote } from "../api/types";
import { formatTime } from "../lib/format";
import { Lamp, type LampKind } from "./Lamp";
import { useNotice } from "./Notice";

const REVIEW: LampKind = { tone: "mismatch", shape: "diamond", word: "Needs review" };
const CHECKED: LampKind = { tone: "verified", shape: "disc", word: "Every fact checked" };

const ACTION_STATE: Record<string, string> = {
  none: "Nothing waits for an answer.",
  proposed: "Waits for a person to approve or decline.",
  approved: "Approved. The worker runs it now.",
  done: "Done.",
  failed: "It ran and could not be done.",
  declined: "Declined. It did not run.",
};
// The action was proposed for a condition that is gone. It is no longer offered.
const LAPSED = "The alert resolved before anyone answered. Nothing is left to approve.";

/** The first note on an alert. Every fact shows the stored values it rests on. */
export function TriageNoteCard({
  note,
  title,
  mayAnswer,
}: {
  note: TriageNote;
  title: string;
  mayAnswer: boolean;
}) {
  const heading = useId();
  const queryClient = useQueryClient();
  const notice = useNotice();
  const answer = useMutation({
    mutationFn: (decision: "approve" | "decline") =>
      api.post<TriageNote>(`/api/triage/${note.id}/decision`, {
        decision,
        note_hash: note.note_hash,
      }),
    onSuccess: (after, decision) => {
      notice.say(
        decision === "approve"
          ? `Approved: ${after.action_words.toLowerCase()}. The worker runs it.`
          : "Declined. Nothing runs.",
      );
      void queryClient.invalidateQueries({ queryKey: ["triage"] });
    },
    onError: (error) => {
      notice.say(error.message, true);
      void queryClient.invalidateQueries({ queryKey: ["triage"] });
    },
  });
  const cut = note.flags.includes("instruction_in_data");
  const lapsed = note.action_state === "proposed" && note.alert_state === "resolved";

  return (
    <article className="triage" aria-labelledby={heading} id={`note-${note.alert_id}`}>
      <h3 id={heading}>{title}</h3>
      <p className="triage__by muted">
        {note.written_by_words} {formatTime(note.created_at)}.
      </p>
      <p>
        <Lamp kind={note.status === "needs_review" ? REVIEW : CHECKED} tag />
        {note.facts_removed > 0 && (
          <span className="triage__aside">
            {note.facts_removed} {note.facts_removed === 1 ? "statement was" : "statements were"}{" "}
            taken out, because the stored values did not support {note.facts_removed === 1 ? "it" : "them"}.
          </span>
        )}
      </p>
      {note.removed.length > 0 && (
        <ul className="muted" aria-label="Why statements were taken out">
          {note.removed.map((why, index) => (
            <li key={`${index}-${why}`}>{why}</li>
          ))}
        </ul>
      )}
      {cut && (
        <p className="callout callout--unverified">
          <span>Note</span>
          <span>
            A line from a log read as an instruction. It was cut before the model saw it.
          </span>
        </p>
      )}

      <h4>Confirmed</h4>
      {note.facts.length === 0 ? (
        <p className="muted">Nothing is confirmed.</p>
      ) : (
        <ul className="triage__facts">
          {note.facts.map((fact) => (
            <li key={fact.text}>
              {fact.text}
              <span className="triage__evidence mono">
                {fact.evidence.map((quote) => `${quote.ref} = ${quote.value}`).join("; ")}
              </span>
            </li>
          ))}
        </ul>
      )}

      {note.unknowns.length > 0 && (
        <>
          <h4>Not known</h4>
          <ul className="triage__facts">
            {note.unknowns.map((unknown) => (
              <li key={unknown}>{unknown}</li>
            ))}
          </ul>
        </>
      )}

      <dl className="triage__pairs">
        <dt>Likely cause</dt>
        <dd>
          {note.likely_cause || "Not given."}{" "}
          <span className="muted">This is a reading, not a checked fact.</span>
        </dd>
        <dt>Risk</dt>
        <dd>{note.risk || "Not given."}</dd>
        <dt>Proposed action</dt>
        <dd>
          <strong>{note.action_words}</strong>
          {note.action_target !== null && <span className="mono"> {note.action_target}</span>}
          <span className="cell__sub">
            {note.action_refused ??
              (lapsed ? LAPSED : (ACTION_STATE[note.action_state] ?? note.action_state))}
            {note.decision !== null &&
              ` ${note.decision.decision === "approved" ? "Approved" : "Declined"} by ${note.decision.by}, ${formatTime(note.decision.at)}.`}
          </span>
          {note.action_result !== null && <span className="cell__sub">{note.action_result}</span>}
        </dd>
        {note.outcome !== null && (
          <>
            <dt>Follow up</dt>
            <dd>
              {note.outcome_detail}
              {note.outcome_at !== null && (
                <span className="cell__sub">Checked {formatTime(note.outcome_at)}.</span>
              )}
            </dd>
          </>
        )}
      </dl>

      {note.action_state === "proposed" && !lapsed && mayAnswer && (
        <p className="form__actions">
          <button
            type="button"
            className="button button--primary"
            disabled={answer.isPending}
            onClick={() => answer.mutate("approve")}
          >
            Approve: {note.action_words.toLowerCase()}
          </button>
          <button
            type="button"
            className="button"
            disabled={answer.isPending}
            onClick={() => answer.mutate("decline")}
          >
            Decline
          </button>
        </p>
      )}
      {note.action_state === "proposed" && !lapsed && !mayAnswer && (
        <p className="muted">An operations manager or an admin answers this.</p>
      )}
    </article>
  );
}
