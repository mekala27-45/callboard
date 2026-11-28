import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";
import type { FormEvent } from "react";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import type { IncidentDetail, TimelineEntry } from "../api/types";
import { can, useMeta, useSession } from "../app/session";
import { addDays, formatDay, formatTime, label } from "../lib/format";
import { fieldErrors, messageOf } from "../lib/forms";
import { Field } from "../ui/Field";
import { FollowUp, incidentLamp } from "../ui/incidents";
import { Lamp } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { ErrorNote, Loading } from "../ui/states";
import { NotFoundPage } from "./NotFound";

const ACTIVE = new Set(["open", "appeal_sent", "waiting_on_platform", "waiting_on_creator"]);

function what(entry: TimelineEntry): string {
  if (entry.kind === "opened") return "Reported";
  if (entry.kind === "note") return "Note";
  const from = incidentLamp(entry.from_state ?? "").word.toLowerCase();
  const to = incidentLamp(entry.to_state ?? "").word.toLowerCase();
  return `Moved from ${from} to ${to}`;
}

/** One account incident: what happened, who owns it, and everything written about it. */
export function IncidentPage() {
  const { incidentId = "" } = useParams();
  const session = useSession();
  const meta = useMeta();
  const incident = useQuery({
    queryKey: ["incident", incidentId],
    queryFn: () => api.get<IncidentDetail>(`/api/health-incidents/${incidentId}`),
    retry: false,
  });

  if (incident.isPending) return <Loading what="the incident" />;
  if (incident.isError) {
    // An incident outside your accounts does not exist for you.
    if (incident.error instanceof ApiError && incident.error.status === 404) {
      return <NotFoundPage />;
    }
    return <ErrorNote error={incident.error} doing="load the incident" />;
  }
  const data = incident.data;
  const today = meta.data?.today ?? "";

  return (
    <>
      <PageHead title={`${label(data.kind)} on ${data.handle}`}>
        <Link to="/health">Account health</Link>. {label(data.platform)} account of{" "}
        <Link to={`/creators/${data.creator_id}`}>{data.creator}</Link>.
      </PageHead>

      <section aria-labelledby="facts">
        <h2 id="facts" className="sr-only">
          The incident
        </h2>
        <dl className="sheet">
          <dt>State</dt>
          <dd>
            <Lamp kind={incidentLamp(data.state)} tag />
          </dd>
          <dt>What happened</dt>
          <dd>{data.summary}</dd>
          <dt>Owner</dt>
          <dd>{data.owner}</dd>
          <dt>Reported</dt>
          <dd>
            {formatTime(data.opened_at)} by {data.opened_by}
          </dd>
          <dt>Case number</dt>
          <dd className={data.platform_reference ? "mono" : "muted"}>
            {data.platform_reference ?? "None yet"}
          </dd>
          <dt>Next follow up</dt>
          <dd>
            <FollowUp incident={data} today={today} />
          </dd>
          {data.ended_at !== null && (
            <>
              <dt>Ended</dt>
              <dd>{formatTime(data.ended_at)}</dd>
            </>
          )}
        </dl>
      </section>

      <section aria-labelledby="timeline">
        <h2 id="timeline">Timeline</h2>
        <p className="section__note muted">
          Oldest first. An entry cannot be changed or removed once it is written.
        </p>
        <ol className="timeline">
          {data.timeline.map((entry, index) => (
            <li key={index}>
              <span className="timeline__when">{formatTime(entry.at)}</span>
              <span className="timeline__what">
                {what(entry)} by {entry.actor}
              </span>
              <span className="timeline__body">{entry.body}</span>
            </li>
          ))}
        </ol>
      </section>

      {can(session.data, "report_health") && <AddNote incident={data} />}
      {data.moves.length > 0 && today !== "" && <MoveIncident incident={data} today={today} />}
      {data.moves.length === 0 && !ACTIVE.has(data.state) && data.state !== "recovered" && (
        <p className="muted">This incident is final. New trouble on the account is a new incident.</p>
      )}
    </>
  );
}

function useSaved(incidentId: number) {
  const queryClient = useQueryClient();
  return (saved: IncidentDetail) => {
    queryClient.setQueryData(["incident", String(incidentId)], saved);
    void queryClient.invalidateQueries({ queryKey: ["incidents"] });
    void queryClient.invalidateQueries({ queryKey: ["accounts"] });
    void queryClient.invalidateQueries({ queryKey: ["today"] });
  };
}

function AddNote({ incident }: { incident: IncidentDetail }) {
  const notice = useNotice();
  const saved = useSaved(incident.id);
  const [body, setBody] = useState("");
  const add = useMutation({
    mutationFn: () =>
      api.post<IncidentDetail>(`/api/health-incidents/${incident.id}/notes`, { body }),
    onSuccess: (detail) => {
      saved(detail);
      setBody("");
      notice.say("Note added to the timeline.");
    },
  });
  const wrong = fieldErrors(add.error);
  const said = messageOf(add.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    add.mutate();
  };
  return (
    <section aria-labelledby="note">
      <h2 id="note">Add a note</h2>
      <form className="form form--narrow" onSubmit={submit}>
        <Field label="What happened since the last entry" error={wrong.body}>
          {(control) => (
            <textarea
              {...control}
              required
              rows={3}
              maxLength={2000}
              value={body}
              onChange={(event) => setBody(event.target.value)}
            />
          )}
        </Field>
        {said && (
          <p className="field__error" role="alert">
            {said}
          </p>
        )}
        <div className="form__actions">
          <button type="submit" className="button" disabled={add.isPending}>
            Add the note
          </button>
        </div>
      </form>
    </section>
  );
}

function MoveIncident({ incident, today }: { incident: IncidentDetail; today: string }) {
  const notice = useNotice();
  const saved = useSaved(incident.id);
  const [to, setTo] = useState(incident.moves[0] ?? "");
  const [note, setNote] = useState("");
  const [reference, setReference] = useState("");
  const [due, setDue] = useState(addDays(today, 2));
  // The service says which moves exist. If the incident moved under us, fall back to one that does.
  const chosen = incident.moves.includes(to) ? to : (incident.moves[0] ?? "");
  const stays = ACTIVE.has(chosen);
  const move = useMutation({
    mutationFn: () =>
      api.post<IncidentDetail>(`/api/health-incidents/${incident.id}/move`, {
        to: chosen,
        note,
        platform_reference: reference || null,
        follow_up_due: stays ? due || null : null,
      }),
    onSuccess: (detail) => {
      saved(detail);
      setNote("");
      setReference("");
      notice.say(`The incident is now ${incidentLamp(detail.state).word.toLowerCase()}.`);
    },
  });
  const wrong = fieldErrors(move.error);
  const said = messageOf(move.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    move.mutate();
  };
  return (
    <section aria-labelledby="move">
      <h2 id="move">Move the incident</h2>
      <form className="form form--narrow" onSubmit={submit}>
        <Field label="New state" error={wrong.to}>
          {(control) => (
            <select {...control} value={chosen} onChange={(event) => setTo(event.target.value)}>
              {incident.moves.map((state) => (
                <option key={state} value={state}>
                  {incidentLamp(state).word}
                </option>
              ))}
            </select>
          )}
        </Field>
        <Field label="What happened" error={wrong.note}>
          {(control) => (
            <textarea
              {...control}
              required
              rows={3}
              maxLength={2000}
              value={note}
              onChange={(event) => setNote(event.target.value)}
            />
          )}
        </Field>
        {(chosen === "appeal_sent" || wrong.platform_reference) && (
          <Field
            label="Case number from the platform"
            error={wrong.platform_reference}
            hint={
              incident.platform_reference
                ? `Leave it empty to keep ${incident.platform_reference}.`
                : undefined
            }
          >
            {(control) => (
              <input
                {...control}
                type="text"
                maxLength={120}
                value={reference}
                onChange={(event) => setReference(event.target.value)}
              />
            )}
          </Field>
        )}
        {stays && (
          <Field
            label="Next follow up"
            error={wrong.follow_up_due}
            hint={`Within 30 days, so by ${formatDay(addDays(today, 30))}.`}
          >
            {(control) => (
              <input
                {...control}
                type="date"
                required
                min={today}
                max={addDays(today, 30)}
                value={due}
                onChange={(event) => setDue(event.target.value)}
              />
            )}
          </Field>
        )}
        {said && (
          <p className="field__error" role="alert">
            {said}
          </p>
        )}
        <div className="form__actions">
          <button type="submit" className="button button--primary" disabled={move.isPending}>
            Move it
          </button>
        </div>
      </form>
    </section>
  );
}
