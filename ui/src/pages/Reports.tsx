import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type {
  Done,
  ModelUsage,
  MorningReport,
  Reliability,
  Scorecards,
  SheetState,
} from "../api/types";
import { can, useMeta, useSession } from "../app/session";
import {
  addDays,
  formatAgo,
  formatCount,
  formatDayWithYear,
  formatDuration,
  formatMoney,
  formatRange,
  formatTime,
  label,
} from "../lib/format";
import { useParam } from "../lib/params";
import { FigureCell } from "../ui/Figure";
import { Lamp, stateLamp } from "../ui/Lamp";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { PeriodPicker } from "../ui/PeriodPicker";
import { Empty, ErrorNote, Loading } from "../ui/states";
import { TableWrap } from "../ui/TableWrap";

const METRICS: [string, string][] = [
  ["views", "Views"],
  ["link_clicks", "Link clicks"],
  ["new_subscribers", "New subscribers"],
  ["net_revenue", "Net revenue"],
];

/** Numbers that leave the console, and how the system itself did this week. */
export function ReportsPage() {
  const session = useSession();
  const meta = useMeta();
  const [first] = useParam("first");
  const [last] = useParam("last");
  const yesterday = meta.data ? addDays(meta.data.today, -1) : "";
  const shownLast = last || yesterday;
  const shownFirst = first || (yesterday ? addDays(yesterday, -6) : "");
  const period = first && last ? `&first=${first}&last=${last}` : "";

  return (
    <>
      <PageHead title="Reports">
        Numbers that leave the console take their status with them. Every export has a status
        column beside each value, and says where each column comes from.
      </PageHead>

      {can(session.data, "export") && shownFirst !== "" && (
        <section aria-labelledby="export">
          <h2 id="export">Export the roll up</h2>
          <PeriodPicker first={shownFirst} last={shownLast} />
          <p className="section__note muted">
            The roll up of the portfolio page for {formatRange(shownFirst, shownLast)}, one row
            per creator. The workbook has a second sheet with the provenance of every column.
            A CSV file holds one sheet, so its provenance is a second file.
          </p>
          <p className="downloads">
            <a className="button button--primary" href={`/api/exports/portfolio?format=xlsx${period}`}>
              Download the workbook
            </a>
            <a className="button" href={`/api/exports/portfolio?format=csv${period}`}>
              Download as CSV
            </a>
            <a
              className="button"
              href={`/api/exports/portfolio?format=csv&sheet=provenance${period}`}
            >
              Download the provenance as CSV
            </a>
          </p>
        </section>
      )}

      <Scorecard />
      <Sheet canRun={can(session.data, "run_job")} canExport={can(session.data, "export")} />
      <OldMorningReport canExport={can(session.data, "export")} />
      {can(session.data, "view_systems") && <ReliabilitySummary />}
      {can(session.data, "view_systems") && <ModelUse />}
    </>
  );
}

function OldMorningReport({ canExport }: { canExport: boolean }) {
  const state = useQuery({
    queryKey: ["reports", "morning"],
    queryFn: () => api.get<MorningReport>("/api/reports/morning"),
  });
  const data = state.data;
  return (
    <section aria-labelledby="morning">
      <h2 id="morning">The morning report, in its old shape</h2>
      <p className="section__note muted">
        A script that one person ran by hand used to write this file. The pipeline writes it
        now, with the same columns, for a day whose revenue is verified. Its total is sales,
        with refunds not taken off, as before.
        {data && ` The old shape is written until ${formatDayWithYear(data.old_shape_until)}.`}
      </p>
      {state.isPending && <Loading what="the morning report" />}
      {state.isError && <ErrorNote error={state.error} doing="load the morning report" />}
      {data &&
        (data.day === null ? (
          <Empty>The morning report has not been written yet. It is written at 7:30.</Empty>
        ) : (
          <p className="downloads">
            <span>
              Written for {formatDayWithYear(data.day)}: {data.creators} creators,{" "}
              <span className="mono">{formatMoney(data.total_cents)}</span> in sales.
            </span>
            {canExport && (
              <a className="button" href="/api/exports/morning-report">
                Download morning_report.csv
              </a>
            )}
          </p>
        ))}
    </section>
  );
}

function ModelUse() {
  const usage = useQuery({
    queryKey: ["ai", "usage"],
    queryFn: () => api.get<ModelUsage>("/api/ai/usage"),
    refetchInterval: 60_000,
  });
  const data = usage.data;
  return (
    <section aria-labelledby="model">
      <h2 id="model">The model</h2>
      <p className="section__note muted">
        A model writes the first note on an alert. It only reads, and what it writes is checked
        by code. Every call is counted here against a budget for the day. At the budget, and
        without a key, the notes are written from the rules.
      </p>
      {usage.isPending && <Loading what="the model ledger" />}
      {usage.isError && <ErrorNote error={usage.error} doing="load the model ledger" />}
      {data && (
        <>
          <dl className="sheet">
            <dt className="muted">Model</dt>
            <dd className="mono">{data.model}</dd>
            <dt className="muted">Key</dt>
            <dd>
              {data.key_set
                ? "Set on this deployment."
                : "Not set on this deployment. Every note is written from the rules."}
            </dd>
            <dt className="muted">Today</dt>
            <dd>
              <span className="mono">{data.spent_cents}</span> of{" "}
              <span className="mono">{data.budget_cents}</span> cents, {data.percent} percent,
              in {data.calls_today} {data.calls_today === 1 ? "call" : "calls"}
            </dd>
            <dt className="muted">Notes today</dt>
            <dd>
              {data.notes_by_model} by the model, {data.notes_by_rules} from the rules
            </dd>
          </dl>
          {data.recent.length > 0 && (
            <TableWrap label="The newest calls to the model">
              <table className="table">
                <caption className="sr-only">The newest calls to the model</caption>
                <thead>
                  <tr>
                    <th scope="col">When</th>
                    <th scope="col">For</th>
                    <th scope="col">Step</th>
                    <th scope="col">Ended</th>
                    <th scope="col" className="num">
                      Tokens in
                    </th>
                    <th scope="col" className="num">
                      Tokens out
                    </th>
                    <th scope="col" className="num">
                      Cents
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.recent.map((call) => (
                    <tr key={`${call.at}-${call.subject}-${call.step}-${call.outcome}`}>
                      <th scope="row">{formatTime(call.at)}</th>
                      <td className="mono">{call.subject}</td>
                      <td className="mono">{call.step}</td>
                      <td>{call.error === null ? label(call.outcome) : label(call.error)}</td>
                      <td className="num mono">{call.input_tokens.toLocaleString("en-US")}</td>
                      <td className="num mono">{call.output_tokens.toLocaleString("en-US")}</td>
                      <td className="num mono">{call.cost_cents}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </>
      )}
    </section>
  );
}

function Scorecard() {
  const cards = useQuery({
    queryKey: ["reports", "scorecard"],
    queryFn: () => api.get<Scorecards>("/api/reports/scorecard"),
  });
  return (
    <section aria-labelledby="scorecard">
      <h2 id="scorecard">Weekly scorecard</h2>
      {cards.isPending && <Loading what="the scorecard" />}
      {cards.isError && <ErrorNote error={cards.error} doing="load the scorecard" />}
      {cards.data && (
        <>
          <p className="section__note muted">
            {formatRange(cards.data.first, cards.data.last)}, {cards.data.timezone}. One line
            per account manager. Each number counts verified cells only.
          </p>
          <TableWrap label="Weekly scorecard">
            <table className="table table--figures">
              <caption className="sr-only">Weekly scorecard by account manager</caption>
              <thead>
                <tr>
                  <th scope="col">Account manager</th>
                  <th scope="col" className="num">
                    Creators
                  </th>
                  <th scope="col" className="num">
                    Accounts
                  </th>
                  {METRICS.filter(([key]) => cards.data.cards.some((c) => key in c.figures)).map(
                    ([key, name]) => (
                      <th key={key} scope="col" className="num">
                        {name}
                      </th>
                    ),
                  )}
                  <th scope="col" className="num">
                    Active incidents
                  </th>
                  <th scope="col" className="num">
                    Follow ups overdue
                  </th>
                </tr>
              </thead>
              <tbody>
                {cards.data.cards.map((card) => (
                  <tr key={card.manager_id}>
                    <th scope="row">
                      <Link to={`/portfolio?manager=${card.manager_id}`}>{card.manager}</Link>
                    </th>
                    <td className="num mono">{card.creators}</td>
                    <td className="num mono">{card.accounts}</td>
                    {METRICS.filter(([key]) => key in card.figures).map(([key, name]) => {
                      const figure = card.figures[key];
                      return (
                        <td key={key} className="num">
                          {figure && (
                            <FigureCell figure={figure} name={`${name}, ${card.manager}`} showExcluded />
                          )}
                        </td>
                      );
                    })}
                    <td className="num mono">{card.active_incidents}</td>
                    <td
                      className={`num mono${card.overdue_follow_ups > 0 ? " cell--mismatch" : ""}`}
                    >
                      {card.overdue_follow_ups}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </TableWrap>
        </>
      )}
    </section>
  );
}

function Sheet({ canRun, canExport }: { canRun: boolean; canExport: boolean }) {
  const queryClient = useQueryClient();
  const notice = useNotice();
  const sheet = useQuery({
    queryKey: ["reports", "sheet"],
    queryFn: () => api.get<SheetState>("/api/reports/sheet"),
    refetchInterval: 20_000,
  });
  const run = useMutation({
    mutationFn: (schedule: string) => api.post<Done>(`/api/systems/schedules/${schedule}/run`),
    onSuccess: (done) => {
      notice.say(done.message, !done.ok);
      void queryClient.invalidateQueries({ queryKey: ["reports", "sheet"] });
    },
    onError: (error) => notice.say(error.message, true),
  });
  const now = new Date();
  const state = sheet.data;
  return (
    <section aria-labelledby="sheet">
      <h2 id="sheet">The agency sheet</h2>
      <p className="section__note muted">
        The roll up and one tab per platform, written every hour for people who work in a
        spreadsheet. Half an hour later the sheet is read back and compared, cell by cell, with
        what was written. This deployment keeps the sheet as a workbook file.
      </p>
      {sheet.isPending && <Loading what="the state of the sheet" />}
      {sheet.isError && <ErrorNote error={sheet.error} doing="load the state of the sheet" />}
      {state && state.written_at === null && (
        <Empty>
          The sheet has not been written yet. It is written at 20 past every hour
          {canRun ? ", or now with the button below." : "."}
        </Empty>
      )}
      {state && state.written_at !== null && state.first !== null && state.last !== null && (
        <dl className="sheet">
          <dt>Written</dt>
          <dd>
            {formatTime(state.written_at)} ({formatAgo(state.written_at, now)}), for{" "}
            {formatRange(state.first, state.last)}
          </dd>
          <dt>Tabs</dt>
          <dd>
            {Object.entries(state.tabs)
              .map(([name, rows]) => `${name} (${formatCount(rows)} rows)`)
              .join(", ")}
          </dd>
          <dt>Read back</dt>
          <dd>
            {state.checked_at === null ? (
              <Lamp kind={{ ...stateLamp("queued"), word: "Not read back yet" }} />
            ) : state.difference_count === 0 ? (
              <>
                <Lamp kind={{ ...stateLamp("ok"), word: "No difference" }} />
                <span className="cell__sub">
                  {formatTime(state.checked_at)}. Every cell holds what was written.
                </span>
              </>
            ) : (
              <>
                <Lamp
                  kind={{
                    ...stateLamp("open"),
                    word: `${formatCount(state.difference_count)} ${
                      state.difference_count === 1 ? "difference" : "differences"
                    }`,
                  }}
                />
                <span className="cell__sub">
                  {formatTime(state.checked_at)}.{" "}
                  <Link to="/runbooks/sheet-drift">Open the runbook</Link>
                </span>
              </>
            )}
          </dd>
        </dl>
      )}
      {state && state.differences.length > 0 && (
        <TableWrap label="Differences in the sheet">
          <table className="table">
            <caption className="sr-only">Where the sheet differs from what was written</caption>
            <thead>
              <tr>
                <th scope="col">Tab</th>
                <th scope="col">Cell</th>
                <th scope="col">What differs</th>
              </tr>
            </thead>
            <tbody>
              {state.differences.map((difference, index) => (
                <tr key={index} className="row--mismatch">
                  <th scope="row">{difference.tab}</th>
                  <td className="mono">{difference.cell || "whole tab"}</td>
                  <td>{difference.problem}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}
      <p className="downloads">
        {canRun && (
          <>
            <button
              type="button"
              className="button"
              disabled={run.isPending}
              onClick={() => run.mutate("sheet.sync")}
            >
              Write the sheet now
            </button>
            <button
              type="button"
              className="button"
              disabled={run.isPending || state?.written_at === null}
              onClick={() => run.mutate("sheet.check")}
            >
              Read it back now
            </button>
          </>
        )}
        {canExport && state !== undefined && state.written_at !== null && (
          <a className="button" href="/api/exports/sheet">
            Download the sheet
          </a>
        )}
      </p>
    </section>
  );
}

function ReliabilitySummary() {
  const summary = useQuery({
    queryKey: ["reports", "reliability"],
    queryFn: () => api.get<Reliability>("/api/reports/reliability"),
  });
  const data = summary.data;
  const letters = data ? Object.entries(data.dead_letters) : [];
  return (
    <section aria-labelledby="reliability">
      <h2 id="reliability">Reliability, last seven days</h2>
      {summary.isPending && <Loading what="the reliability summary" />}
      {summary.isError && <ErrorNote error={summary.error} doing="load the reliability summary" />}
      {data && (
        <>
          <p className="section__note muted">
            What went wrong in the system itself, and how long people took. A rule is checked
            every minute, so an alert opens within a minute of its cause.
          </p>
          {data.alerts.length === 0 ? (
            <Empty>No alert opened in the last seven days.</Empty>
          ) : (
            <TableWrap label="Alerts by rule">
              <table className="table">
                <caption className="sr-only">Alerts by rule</caption>
                <thead>
                  <tr>
                    <th scope="col">Rule</th>
                    <th scope="col" className="num">
                      Opened
                    </th>
                    <th scope="col" className="num">
                      Still open
                    </th>
                    <th scope="col" className="num">
                      Median time to acknowledge
                    </th>
                    <th scope="col" className="num">
                      Median time to resolve
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.alerts.map((line) => (
                    <tr key={line.rule}>
                      <th scope="row">{line.name}</th>
                      <td className="num mono">{line.opened}</td>
                      <td className="num mono">{line.still_open}</td>
                      <td className="num mono">
                        {line.median_seconds_to_acknowledge === null
                          ? "none yet"
                          : formatDuration(line.median_seconds_to_acknowledge)}
                      </td>
                      <td className="num mono">
                        {line.median_seconds_to_resolve === null
                          ? "none yet"
                          : formatDuration(line.median_seconds_to_resolve)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
          <ul className="list list--plain">
            <li>
              {data.runs.length === 0
                ? "No job run failed or was deferred."
                : `Job runs that failed or were asked to wait: ${data.runs
                    .map(
                      (run) =>
                        `${label(run.job_type)} (${run.failed} failed, ${run.deferred} deferred, of ${formatCount(run.runs)})`,
                    )
                    .join("; ")}.`}
            </li>
            <li>
              {letters.length === 0
                ? "No delivery was set aside as a dead letter."
                : `Dead letters: ${letters.map(([source, count]) => `${count} from ${label(source)}`).join(", ")}.`}
            </li>
            <li>
              {data.monitor_checks === 0
                ? "The outside monitor has not reported in this time."
                : `The outside monitor reported ${formatCount(data.monitor_checks)} times and failed ${formatCount(data.monitor_failures)} times.`}
            </li>
          </ul>
        </>
      )}
    </section>
  );
}
