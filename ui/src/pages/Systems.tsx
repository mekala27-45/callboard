import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type { AuditOut, Done, IntegrationOut, RunOut, ScheduleOut, Systems } from "../api/types";
import { can, useSession } from "../app/session";
import {
  cronWords,
  formatAgo,
  formatCount,
  formatDuration,
  formatTime,
  formatUntil,
  label,
} from "../lib/format";
import { Lamp, stateLamp } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { TableWrap } from "../ui/TableWrap";
import { Empty, ErrorNote, Loading } from "../ui/states";

/** Run an action on the service, say what it answered, and reload the page data. */
function useAction(path: (id: string) => string) {
  const queryClient = useQueryClient();
  const notice = useNotice();
  return useMutation({
    mutationFn: (id: string) => api.post<Done>(path(id)),
    onSuccess: (done) => {
      notice.say(done.message, !done.ok);
      void queryClient.invalidateQueries({ queryKey: ["systems"] });
    },
    onError: (error) => notice.say(error.message, true),
  });
}

function durationOf(run: RunOut): string {
  const ms = new Date(run.ended_at).getTime() - new Date(run.started_at).getTime();
  return ms < 1000 ? `${Math.max(ms, 0)} ms` : formatDuration(Math.round(ms / 1000));
}

export function SystemsPage() {
  const session = useSession();
  const me = session.data;
  const systems = useQuery({
    queryKey: ["systems"],
    queryFn: () => api.get<Systems>("/api/systems"),
    refetchInterval: 15_000,
    placeholderData: keepPreviousData,
  });
  const audit = useQuery({
    queryKey: ["systems", "audit"],
    queryFn: () => api.get<AuditOut[]>("/api/systems/audit"),
    enabled: can(me, "view_audit"),
  });
  const reconnect = useAction((kind) => `/api/systems/integrations/${kind}/reconnect`);
  const runNow = useAction((name) => `/api/systems/schedules/${name}/run`);
  const replayLetter = useAction((id) => `/api/systems/dead-letters/${id}/replay`);
  const replayJob = useAction((id) => `/api/systems/jobs/${id}/replay`);
  const handled = useAction((id) => `/api/systems/dead-letters/${id}/handled`);

  if (systems.isPending) return <Loading what="the systems page" />;
  if (systems.isError) return <ErrorNote error={systems.error} doing="load the systems page" />;

  const data = systems.data;
  const now = new Date(data.as_of);
  const uptime = data.uptime;
  const sources = Object.entries(data.inbox_24h);

  return (
    <>
      <PageHead title="Systems">
        Version <span className="mono">{data.version}</span> at commit{" "}
        <span className="mono">{data.commit.slice(0, 7)}</span>. As of{" "}
        {formatTime(data.as_of)}.
      </PageHead>

      <section aria-labelledby="integrations">
        <h2 id="integrations">Integrations</h2>
        <TableWrap label="Integrations">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Integration</th>
                <th scope="col">State</th>
                <th scope="col">Next action</th>
                <th scope="col">Last success</th>
                <th scope="col" className="wide">
                  Credential expires
                </th>
                <th scope="col" className="wide">
                  Owner
                </th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.integrations.map((integration) => (
                <IntegrationRow
                  key={integration.kind}
                  integration={integration}
                  now={now}
                  onReconnect={
                    can(me, "reconnect") ? () => reconnect.mutate(integration.kind) : undefined
                  }
                  busy={reconnect.isPending}
                />
              ))}
            </tbody>
          </table>
        </TableWrap>
      </section>

      <div className="columns">
        <section aria-labelledby="queue">
          <h2 id="queue">Queue</h2>
          <dl className="pairs">
            <dt>Waiting</dt>
            <dd className="mono">{formatCount(data.queue.queued)}</dd>
            <dt>Running</dt>
            <dd className="mono">{formatCount(data.queue.running)}</dd>
            <dt>Dead</dt>
            <dd className={`mono${data.queue.dead > 0 ? " cell--mismatch" : ""}`}>
              {formatCount(data.queue.dead)}
            </dd>
            <dt>Oldest due job</dt>
            <dd>
              {data.queue.oldest_due_seconds === null
                ? "Nothing is overdue"
                : `Waiting ${formatDuration(data.queue.oldest_due_seconds)}`}
            </dd>
          </dl>
        </section>

        <section aria-labelledby="inbox">
          <h2 id="inbox">Webhooks in the last 24 hours</h2>
          {sources.length === 0 ? (
            <Empty>No delivery has arrived yet.</Empty>
          ) : (
            <TableWrap label="Webhooks in the last 24 hours">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Source</th>
                    <th scope="col" className="num">
                      Received
                    </th>
                    <th scope="col" className="num">
                      Duplicates
                    </th>
                    <th scope="col" className="num">
                      Refused
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {sources.map(([source, stats]) => (
                    <tr key={source}>
                      <th scope="row">{label(source)}</th>
                      <td className="num mono">{formatCount(stats.received)}</td>
                      <td className="num mono">{formatCount(stats.duplicates)}</td>
                      <td className={`num mono${stats.refused > 0 ? " cell--mismatch" : ""}`}>
                        {formatCount(stats.refused)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </section>

        <section aria-labelledby="uptime">
          <h2 id="uptime">Uptime from outside</h2>
          {uptime.checks === 0 ? (
            <Empty>
              The outside monitor has not reported yet. It runs every fifteen minutes once the
              live address is set in its workflow.
            </Empty>
          ) : (
            <dl className="pairs">
              <dt>Last seven days</dt>
              <dd className="mono">
                {uptime.percent === null ? "no data" : `${uptime.percent.toFixed(2)}%`}
              </dd>
              <dt>Checks passed</dt>
              <dd className="mono">
                {formatCount(uptime.passed)} of {formatCount(uptime.checks)}
              </dd>
              <dt>Last check</dt>
              <dd>
                <Lamp kind={stateLamp(uptime.last_ok ? "ok" : "failed")} />
                {uptime.last_check_at !== null && (
                  <span className="cell__sub">{formatAgo(uptime.last_check_at, now)}</span>
                )}
              </dd>
            </dl>
          )}
        </section>
      </div>

      <section aria-labelledby="schedules">
        <h2 id="schedules">Schedules</h2>
        <TableWrap label="Schedules">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Schedule</th>
                <th scope="col">Last run</th>
                <th scope="col">Next run</th>
                <th scope="col" className="wide">
                  When
                </th>
                <th scope="col" className="wide">
                  Owner
                </th>
                <th scope="col">
                  <span className="sr-only">Actions</span>
                </th>
              </tr>
            </thead>
            <tbody>
              {data.schedules.map((schedule) => (
                <ScheduleRow
                  key={schedule.name}
                  schedule={schedule}
                  now={now}
                  onRun={can(me, "run_job") ? () => runNow.mutate(schedule.name) : undefined}
                  busy={runNow.isPending}
                />
              ))}
            </tbody>
          </table>
        </TableWrap>
      </section>

      <section aria-labelledby="dead">
        <h2 id="dead">Dead letters and dead jobs</h2>
        <p className="muted section__note">
          Replay runs a stored delivery through processing again. Mark handled closes a letter
          whose data has come in another way. <Link to="/runbooks/dead-letters">The runbook</Link>{" "}
          says when to use which.
        </p>
        {data.dead_letters.length === 0 && data.dead_jobs.length === 0 ? (
          <Empty>Nothing is set aside. Every delivery and every job went through.</Empty>
        ) : (
          <TableWrap label="Dead letters and dead jobs">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">What</th>
                  <th scope="col">Why it was set aside</th>
                  <th scope="col">When</th>
                  <th scope="col">
                    <span className="sr-only">Actions</span>
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.dead_letters.map((letter) => (
                  <tr key={`letter-${letter.id}`}>
                    <th scope="row">
                      {label(letter.kind)} from {label(letter.source)}
                      <span className="cell__sub mono">{letter.reference}</span>
                    </th>
                    <td>{letter.reason}</td>
                    <td>{formatAgo(letter.created_at, now)}</td>
                    <td className="actions">
                      {can(me, "replay") && (
                        <>
                          <button
                            type="button"
                            className="button"
                            disabled={replayLetter.isPending}
                            onClick={() => replayLetter.mutate(String(letter.id))}
                          >
                            Replay
                          </button>{" "}
                          <button
                            type="button"
                            className="button"
                            disabled={handled.isPending}
                            onClick={() => handled.mutate(String(letter.id))}
                          >
                            Mark handled
                          </button>
                        </>
                      )}
                    </td>
                  </tr>
                ))}
                {data.dead_jobs.map((run) => (
                  <tr key={`job-${run.id}`}>
                    <th scope="row">
                      Job {label(run.job_type)}
                      <span className="cell__sub">
                        {run.integration ? `${label(run.integration)}, ` : ""}
                        {run.attempt} attempts
                      </span>
                    </th>
                    <td>{run.error ?? "No error was recorded."}</td>
                    <td>{formatAgo(run.ended_at, now)}</td>
                    <td className="actions">
                      {can(me, "replay") && run.job_id !== null && (
                        <button
                          type="button"
                          className="button"
                          disabled={replayJob.isPending}
                          onClick={() => replayJob.mutate(String(run.job_id))}
                        >
                          Replay
                        </button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        )}
      </section>

      <section aria-labelledby="runs">
        <h2 id="runs">Recent runs</h2>
        <TableWrap label="Recent runs" capped>
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Job</th>
                <th scope="col">Result</th>
                <th scope="col">Started</th>
                <th scope="col" className="num">
                  Took
                </th>
                <th scope="col" className="num wide">
                  Rows read
                </th>
                <th scope="col" className="num wide">
                  Rows written
                </th>
                <th scope="col" className="wide">
                  Correlation id
                </th>
              </tr>
            </thead>
            <tbody>
              {data.runs.map((run) => (
                <tr key={run.id}>
                  <th scope="row">
                    {label(run.job_type)}
                    {run.integration && <span className="cell__sub">{label(run.integration)}</span>}
                  </th>
                  <td>
                    <Lamp kind={stateLamp(run.status)} />
                    {run.error && <span className="cell__sub">{run.error}</span>}
                  </td>
                  <td>{formatTime(run.started_at)}</td>
                  <td className="num mono">{durationOf(run)}</td>
                  <td className="num mono wide">{formatCount(run.rows_read)}</td>
                  <td className="num mono wide">{formatCount(run.rows_written)}</td>
                  <td className="mono wide">{run.correlation_id.slice(0, 12)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </section>

      <section aria-labelledby="registry">
        <h2 id="registry">Who owns what</h2>
        <p className="muted section__note">
          Every alert rule has an owner, a backup and a runbook. Nothing depends on one person.
        </p>
        <TableWrap label="Who owns what">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Alert rule</th>
                <th scope="col">Severity</th>
                <th scope="col">Owner</th>
                <th scope="col">Backup</th>
                <th scope="col" className="wide">
                  Runbook
                </th>
              </tr>
            </thead>
            <tbody>
              {data.registry.map((rule) => (
                <tr key={rule.key}>
                  <th scope="row">
                    {rule.name}
                    <span className="cell__sub">{rule.description}</span>
                  </th>
                  <td>{label(rule.severity)}</td>
                  <td>{rule.owner}</td>
                  <td>{rule.backup}</td>
                  <td className="wide">
                    <Link to={`/runbooks/${rule.runbook}`}>Open the runbook</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </section>

      {can(me, "view_audit") && (
        <section aria-labelledby="audit">
          <h2 id="audit">Audit log</h2>
          {audit.isPending && <Loading what="the audit log" />}
          {audit.isError && <ErrorNote error={audit.error} doing="load the audit log" />}
          {audit.data && audit.data.length === 0 && <Empty>Nobody has changed anything yet.</Empty>}
          {audit.data && audit.data.length > 0 && (
            <TableWrap label="Audit log" capped>
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">When</th>
                    <th scope="col">Who</th>
                    <th scope="col">Did what</th>
                    <th scope="col">To what</th>
                    <th scope="col" className="wide">
                      Before and after
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {audit.data.map((entry) => (
                    <tr key={entry.id}>
                      <th scope="row">{formatTime(entry.at)}</th>
                      <td>{entry.actor}</td>
                      <td className="mono">{entry.action}</td>
                      <td className="mono">
                        {entry.entity} {entry.entity_id}
                      </td>
                      <td className="mono wide">
                        {entry.before ? JSON.stringify(entry.before) : "none"} to{" "}
                        {entry.after ? JSON.stringify(entry.after) : "none"}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </section>
      )}
    </>
  );
}

interface IntegrationRowProps {
  integration: IntegrationOut;
  now: Date;
  onReconnect?: () => void;
  busy: boolean;
}

function IntegrationRow({ integration, now, onReconnect, busy }: IntegrationRowProps) {
  const broken = integration.state === "needs_reconnect";
  return (
    <tr className={broken ? "row--mismatch" : undefined}>
      <th scope="row">{label(integration.kind)}</th>
      <td>
        <Lamp kind={stateLamp(integration.state)} />
        {integration.last_error && <span className="cell__sub">{integration.last_error}</span>}
      </td>
      <td>{integration.next_action}</td>
      <td>
        {integration.last_success_at === null
          ? "Never"
          : formatAgo(integration.last_success_at, now)}
      </td>
      <td className="wide">
        {integration.credential_expires_at === null
          ? "No expiry"
          : formatUntil(integration.credential_expires_at, now)}
      </td>
      <td className="wide nowrap">
        {integration.owner}
        <span className="cell__sub nowrap">Backup {integration.backup}</span>
      </td>
      <td className="actions">
        {onReconnect && (
          <button
            type="button"
            className={`button${broken ? " button--primary" : ""}`}
            disabled={busy}
            onClick={onReconnect}
          >
            Reconnect
          </button>
        )}
      </td>
    </tr>
  );
}

interface ScheduleRowProps {
  schedule: ScheduleOut;
  now: Date;
  onRun?: () => void;
  busy: boolean;
}

function ScheduleRow({ schedule, now, onRun, busy }: ScheduleRowProps) {
  return (
    <tr>
      <th scope="row">
        <span className="mono">{schedule.name}</span>
        {!schedule.enabled && <span className="cell__sub">Switched off</span>}
      </th>
      <td>
        {schedule.last_run_status === null ? (
          "Has not run yet"
        ) : (
          <>
            <Lamp kind={stateLamp(schedule.last_run_status)} />
            {schedule.last_run_at !== null && (
              <span className="cell__sub">{formatAgo(schedule.last_run_at, now)}</span>
            )}
          </>
        )}
      </td>
      <td>{formatUntil(schedule.next_run_at, now)}</td>
      <td className="wide">
        {cronWords(schedule.cron)}
        <span className="cell__sub mono">{schedule.cron}</span>
      </td>
      <td className="wide nowrap">
        {schedule.owner}
        <span className="cell__sub nowrap">Backup {schedule.backup}</span>
      </td>
      <td className="actions">
        {onRun && (
          <button type="button" className="button" disabled={busy} onClick={onRun}>
            Run now
          </button>
        )}
      </td>
    </tr>
  );
}
