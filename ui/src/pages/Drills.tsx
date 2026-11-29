import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useId, useState } from "react";
import type { FormEvent } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { DrillOut } from "../api/types";
import { can, useSession } from "../app/session";
import { formatTime, label } from "../lib/format";
import { fieldErrors, messageOf } from "../lib/forms";
import { Field } from "../ui/Field";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { ErrorNote, Loading } from "../ui/states";

export function DrillsPage() {
  const session = useSession();
  const drills = useQuery({
    queryKey: ["drills"],
    queryFn: () => api.get<DrillOut[]>("/api/drills"),
  });
  return (
    <>
      <PageHead title="Drills">
        A drill breaks one thing on purpose, on the simulated vendors, and walks you through
        seeing it and fixing it. Record what you saw when you are done. A runbook that nobody
        has followed is a guess.
      </PageHead>
      {drills.isPending && <Loading what="the drills" />}
      {drills.isError && <ErrorNote error={drills.error} doing="load the drills" />}
      <div className="triages">
        {(drills.data ?? []).map((drill) => (
          <Drill
            key={drill.key}
            drill={drill}
            mayStart={can(session.data, "use_chaos")}
            mayRecord={can(session.data, "record_drill")}
          />
        ))}
      </div>
    </>
  );
}

function Drill({
  drill,
  mayStart,
  mayRecord,
}: {
  drill: DrillOut;
  mayStart: boolean;
  mayRecord: boolean;
}) {
  const heading = useId();
  const queryClient = useQueryClient();
  const notice = useNotice();
  const [minutes, setMinutes] = useState("");
  const [note, setNote] = useState("");
  const fault = drill.fault;

  const start = useMutation({
    mutationFn: async () => {
      if (fault === null) return;
      await api.post("/upstream/admin/faults", fault);
      if (drill.resend > 0) {
        await api.post("/upstream/admin/resend", {
          integration: fault.integration,
          count: drill.resend,
        });
      }
    },
    onSuccess: () => {
      if (fault === null) return;
      notice.say(
        `Started ${label(fault.kind).toLowerCase()} on ${label(fault.integration)} for ${fault.minutes} minutes. Follow the steps.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["systems"] });
    },
    onError: (error) => notice.say(error.message, true),
  });
  const record = useMutation({
    mutationFn: () =>
      api.post(`/api/drills/${drill.key}/completions`, { minutes: Number(minutes) || 0, note }),
    onSuccess: () => {
      notice.say(`Recorded: ${drill.name}.`);
      setMinutes("");
      setNote("");
      void queryClient.invalidateQueries({ queryKey: ["drills"] });
    },
  });
  const errors = fieldErrors(record.error);
  const said = messageOf(record.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    record.mutate();
  };

  return (
    <article className="triage" aria-labelledby={heading}>
      <h2 id={heading}>{drill.name}</h2>
      <p className="triage__by muted">{drill.teaches}</p>

      <h3>Do</h3>
      <ol className="triage__facts">
        {drill.steps.map((step) => (
          <li key={step}>{step}</li>
        ))}
      </ol>
      <h3>Look for</h3>
      <ul className="triage__facts">
        {drill.expect.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ul>
      <h3>Recover</h3>
      <ol className="triage__facts">
        {drill.recover.map((line) => (
          <li key={line}>{line}</li>
        ))}
      </ol>

      <p className="form__actions">
        {fault !== null && mayStart && (
          <button
            type="button"
            className="button"
            disabled={start.isPending}
            onClick={() => start.mutate()}
          >
            Start the fault
          </button>
        )}
        {drill.runbook !== null && <Link to={`/runbooks/${drill.runbook}`}>Open the runbook</Link>}
      </p>
      {fault !== null && !mayStart && (
        <p className="muted">An admin starts the fault. You can follow and record the drill.</p>
      )}

      {mayRecord && (
        <form className="form form--row" onSubmit={submit} aria-label={`Record: ${drill.name}`}>
          <Field label="Minutes it took" error={errors.minutes}>
            {(control) => (
              <input
                {...control}
                type="number"
                inputMode="numeric"
                min={1}
                max={1440}
                value={minutes}
                onChange={(event) => setMinutes(event.target.value)}
              />
            )}
          </Field>
          <Field label="What you saw" error={errors.note}>
            {(control) => (
              <input
                {...control}
                type="text"
                value={note}
                onChange={(event) => setNote(event.target.value)}
              />
            )}
          </Field>
          <button type="submit" className="button button--primary" disabled={record.isPending}>
            Record the drill
          </button>
          {said !== null && (
            <p className="form__said" role="alert">
              {said}
            </p>
          )}
        </form>
      )}

      <h3>Done so far</h3>
      {drill.completions.length === 0 ? (
        <p className="muted">Nobody has recorded this drill yet.</p>
      ) : (
        <ul className="triage__facts">
          {drill.completions.map((done) => (
            <li key={done.id}>
              {done.by}, {formatTime(done.at)}, {done.minutes} {done.minutes === 1 ? "minute" : "minutes"}
              {done.passed ? "" : ", did not pass"}
              <span className="triage__evidence">{done.note}</span>
            </li>
          ))}
        </ul>
      )}
      {drill.times_completed > drill.completions.length && (
        <p className="muted">{drill.times_completed} in all. The newest are shown.</p>
      )}
    </article>
  );
}
