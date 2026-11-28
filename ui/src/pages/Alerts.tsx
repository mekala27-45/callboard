import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type { AlertOut, TriageNote } from "../api/types";
import { can, useOpenAlerts, useSession } from "../app/session";
import { formatAgo, formatDuration, formatTime, label } from "../lib/format";
import { useParam } from "../lib/params";
import { Lamp, stateLamp, type LampKind } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { TableWrap } from "../ui/TableWrap";
import { TriageNoteCard } from "../ui/TriageNote";
import { Empty, ErrorNote, Loading } from "../ui/states";

const SEVERITY: Record<string, LampKind> = {
  high: { tone: "mismatch", shape: "diamond", word: "High" },
  medium: { tone: "unverified", shape: "ring", word: "Medium" },
  low: { tone: "stale", shape: "half", word: "Low" },
};

export function AlertsPage() {
  const session = useSession();
  const me = session.data;
  const [show, setShow] = useParam("show", "open");
  const all = show === "all";
  const queryClient = useQueryClient();
  const notice = useNotice();
  const open = useOpenAlerts(true);
  const history = useQuery({
    queryKey: ["alerts", "all"],
    queryFn: () => api.get<AlertOut[]>("/api/alerts", { state: "all" }),
    enabled: all,
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });
  const change = useMutation({
    mutationFn: ({ id, action }: { id: number; action: "acknowledge" | "resolve" }) =>
      api.post<AlertOut>(`/api/alerts/${id}/${action}`),
    onSuccess: (alert, { action }) => {
      notice.say(
        action === "acknowledge"
          ? `Acknowledged: ${alert.title}. It stays open until its condition clears.`
          : `Resolved: ${alert.title}. It stays quiet for a day.`,
      );
      void queryClient.invalidateQueries({ queryKey: ["alerts"] });
      void queryClient.invalidateQueries({ queryKey: ["today"] });
    },
    onError: (error) => notice.say(error.message, true),
  });

  const notes = useQuery({
    queryKey: ["triage", all ? "all" : "live"],
    queryFn: () => api.get<TriageNote[]>("/api/triage", { state: all ? "all" : "live" }),
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });

  const current = all ? history : open;
  const now = new Date();
  const rows = current.data ?? [];
  const noteOf = new Map((notes.data ?? []).map((note) => [note.alert_id, note]));
  const withNotes = rows.filter((alert) => noteOf.has(alert.id));

  return (
    <>
      <PageHead title="Alerts">
        An alert opens when its condition appears and resolves itself when the condition clears.
        Rules are checked every minute. Each one has an owner, a backup and a runbook.
      </PageHead>

      <div className="tabs" role="group" aria-label="Which alerts to show">
        <button
          type="button"
          className={`tab${all ? "" : " tab--here"}`}
          aria-pressed={!all}
          onClick={() => setShow("open")}
        >
          Open
          <span className="tab__count mono">{open.data?.length ?? 0}</span>
        </button>
        <button
          type="button"
          className={`tab${all ? " tab--here" : ""}`}
          aria-pressed={all}
          onClick={() => setShow("all")}
        >
          All, with the resolved ones
        </button>
      </div>

      {current.isPending && <Loading what="the alerts" />}
      {current.isError && <ErrorNote error={current.error} doing="load the alerts" />}
      {current.isSuccess && rows.length === 0 && (
        <Empty>
          {all ? "No alert has ever opened." : "No alert is open. Nothing needs a person right now."}
        </Empty>
      )}
      {rows.length > 0 && (
        <TableWrap label={all ? "All alerts" : "Open alerts"}>
          <table className="table">
            <caption className="sr-only">{all ? "All alerts" : "Open alerts"}</caption>
            <thead>
              <tr>
                <th scope="col">Alert</th>
                <th scope="col">Severity</th>
                <th scope="col">State</th>
                <th scope="col">Owner</th>
                <th scope="col" className="wide">
                  Opened
                </th>
                <th scope="col" className="wide">
                  Acknowledged
                </th>
                {all && (
                  <th scope="col" className="wide">
                    Resolved
                  </th>
                )}
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((alert) => (
                <tr key={alert.id}>
                  <th scope="row">
                    {alert.title}
                    <span className="cell__sub">
                      <Link to={`/runbooks/${alert.runbook}`}>Open the runbook</Link>
                      {noteOf.has(alert.id) && (
                        <>
                          {" "}
                          <a href={`#note-${alert.id}`}>Read the first note</a>
                        </>
                      )}
                    </span>
                  </th>
                  <td>
                    <Lamp kind={SEVERITY[alert.severity] ?? stateLamp(alert.severity)} tag />
                  </td>
                  <td>
                    <Lamp kind={stateLamp(alert.state)} />
                  </td>
                  <td>
                    {alert.owner}
                    <span className="cell__sub">Backup {alert.backup}</span>
                  </td>
                  <td className="wide">
                    {formatTime(alert.opened_at)}
                    <span className="cell__sub">{formatAgo(alert.opened_at, now)}</span>
                  </td>
                  <td className="wide">
                    {alert.acknowledged_at === null ? (
                      <span className="muted">Not yet</span>
                    ) : (
                      <>
                        {alert.acknowledged_by ?? "Someone"}
                        {alert.seconds_to_acknowledge !== null && (
                          <span className="cell__sub">
                            after {formatDuration(alert.seconds_to_acknowledge)}
                          </span>
                        )}
                      </>
                    )}
                  </td>
                  {all && (
                    <td className="wide">
                      {alert.resolved_at === null ? (
                        <span className="muted">Not yet</span>
                      ) : (
                        <>
                          {label(alert.resolved_by ?? "someone")}
                          {alert.seconds_to_resolve !== null && (
                            <span className="cell__sub">
                              after {formatDuration(alert.seconds_to_resolve)}
                            </span>
                          )}
                        </>
                      )}
                    </td>
                  )}
                  <td className="actions">
                    {alert.state === "open" && can(me, "ack_alert") && (
                      <button
                        type="button"
                        className="button"
                        disabled={change.isPending}
                        onClick={() => change.mutate({ id: alert.id, action: "acknowledge" })}
                      >
                        Acknowledge
                      </button>
                    )}{" "}
                    {alert.state !== "resolved" && can(me, "resolve_alert") && (
                      <button
                        type="button"
                        className="button"
                        disabled={change.isPending}
                        onClick={() => change.mutate({ id: alert.id, action: "resolve" })}
                      >
                        Resolve by hand
                      </button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}

      {withNotes.length > 0 && (
        <section aria-labelledby="first-notes">
          <h2 id="first-notes">First notes</h2>
          <p className="section__note muted">
            Each alert gets one note when it opens. A note states only what the stored values
            support, and it may propose one action. Nothing runs until a person approves it.
          </p>
          <div className="triages">
            {withNotes.map((alert) => {
              const note = noteOf.get(alert.id);
              return note === undefined ? null : (
                <TriageNoteCard
                  key={note.id}
                  note={note}
                  title={alert.title}
                  mayAnswer={can(me, "approve_action")}
                />
              );
            })}
          </div>
        </section>
      )}
    </>
  );
}
