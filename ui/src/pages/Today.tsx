import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import { api } from "../api/client";
import type { CadenceItem, Today } from "../api/types";
import { can, useMeta, useSession } from "../app/session";
import { formatAgo, formatCount, formatDay, formatDayFull, formatTime, label } from "../lib/format";
import { useParam } from "../lib/params";
import { incidentLamp } from "../ui/incidents";
import { CADENCE_LAMP, Lamp, stateLamp } from "../ui/Lamp";
import { PageHead } from "../ui/PageHead";
import { Empty, ErrorNote, Loading } from "../ui/states";
import { TableWrap } from "../ui/TableWrap";

type Show = "due" | "missed" | "cannot_confirm";

const SHOWS: { value: Show; name: string }[] = [
  { value: "due", name: "Due today" },
  { value: "missed", name: "Missed yesterday" },
  { value: "cannot_confirm", name: "Cannot confirm" },
];

const NOTHING: Record<Show, string> = {
  due: "Nothing is left to post today. Every planned post that could be confirmed is out.",
  missed: "Nothing was missed yesterday.",
  cannot_confirm: "Every account has posting data fresh enough to judge.",
};

/** The newest pull among the rows, so the page can say how fresh the board is. */
function dataThrough(items: CadenceItem[]): string | null {
  let newest: string | null = null;
  for (const item of items) {
    if (item.data_through !== null && (newest === null || item.data_through > newest)) {
      newest = item.data_through;
    }
  }
  return newest;
}

export function TodayPage() {
  const meta = useMeta();
  const session = useSession();
  const [show, setShow] = useParam("show", "due");
  const [operator, setOperator] = useParam("operator");
  const [platform, setPlatform] = useParam("platform");
  const today = useQuery({
    queryKey: ["today"],
    queryFn: () => api.get<Today>("/api/today"),
    refetchInterval: 30_000,
    placeholderData: keepPreviousData,
  });

  if (today.isPending) return <Loading what="the board for today" />;
  if (today.isError) return <ErrorNote error={today.error} doing="load the board for today" />;

  const board = today.data;
  const lists: Record<Show, CadenceItem[]> = {
    due: board.due,
    missed: board.missed,
    cannot_confirm: board.cannot_confirm,
  };
  const current: Show = show === "missed" || show === "cannot_confirm" ? show : "due";
  const person = board.by_operator.find((load) => String(load.person_id) === operator);
  const rows = lists[current]
    .filter((item) => person === undefined || item.owner === person.name)
    .filter((item) => platform === "" || item.platform === platform);
  const fresh = dataThrough([...board.due, ...board.missed]);
  const now = new Date(board.as_of);
  const count = (state: string) => board.counts[state] ?? 0;

  return (
    <>
      <PageHead title="Today">
        {formatDayFull(board.day)}.{" "}
        {fresh === null
          ? "No posting data has come in yet."
          : `Posting data through ${formatTime(fresh, board.day)}, ${formatAgo(fresh, now)}.`}
      </PageHead>

      {count("cannot_confirm") > 0 && (
        <p className="callout callout--stale">
          <Lamp kind={CADENCE_LAMP.cannot_confirm} wordHidden />
          <span>
            {formatCount(count("cannot_confirm"))} planned{" "}
            {count("cannot_confirm") === 1 ? "post has" : "posts have"} data too old to judge.
            They are listed under Cannot confirm, never under Missed.
          </span>
        </p>
      )}

      <div className={board.by_operator.length > 1 ? "overview" : undefined}>
        {board.by_operator.length > 1 && (
          <section aria-labelledby="by-operator">
            <h2 id="by-operator">By operator</h2>
            <TableWrap label="By operator">
              <table className="table">
                <thead>
                  <tr>
                    <th scope="col">Operator</th>
                    <th scope="col" className="num">
                      Accounts
                    </th>
                    <th scope="col" className="num">
                      Done
                    </th>
                    <th scope="col" className="num">
                      Due
                    </th>
                    <th scope="col" className="num">
                      Missed
                    </th>
                    <th scope="col" className="num">
                      Cannot confirm
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {board.by_operator.map((load) => (
                    <tr key={load.person_id}>
                      <th scope="row" className="nowrap">
                        <Link to={`/?operator=${load.person_id}`}>{load.name}</Link>
                      </th>
                      <td className="num mono">{load.accounts}</td>
                      <td className="num mono">{load.done}</td>
                      <td className="num mono">{load.due}</td>
                      <td className={`num mono${load.missed > 0 ? " cell--mismatch" : ""}`}>
                        {load.missed}
                      </td>
                      <td className={`num mono${load.cannot_confirm > 0 ? " cell--stale" : ""}`}>
                        {load.cannot_confirm}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          </section>
        )}

        <div>
          {/* An operator is not sent the alerts. An empty list here would read as all clear. */}
          {can(session.data, "ack_alert") && (
            <section aria-labelledby="open-alerts">
              <h2 id="open-alerts">Open alerts</h2>
              {board.alerts.length === 0 ? (
                <Empty>No alert is open.</Empty>
              ) : (
                <ul className="list">
                  {board.alerts.map((alert) => (
                    <li key={alert.id}>
                      <Lamp kind={stateLamp(alert.state)} tag />
                      <span>
                        {alert.title}
                        <span className="cell__sub">
                          {label(alert.severity)} severity. Owner {alert.owner}. Opened{" "}
                          {formatAgo(alert.opened_at, now)}.{" "}
                          <Link to={`/runbooks/${alert.runbook}`}>Open the runbook</Link>
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {can(session.data, "view_health") && (
            <section aria-labelledby="account-incidents">
              <h2 id="account-incidents">Account incidents</h2>
              {board.incidents.length === 0 ? (
                <Empty>No account has trouble right now.</Empty>
              ) : (
                <ul className="list">
                  {board.incidents.map((incident) => (
                    <li key={incident.id}>
                      <Lamp kind={incidentLamp(incident.state)} tag />
                      <span>
                        <Link to={`/health/${incident.id}`}>
                          {label(incident.kind)} on <span className="mono">{incident.handle}</span>
                        </Link>
                        <span className="cell__sub">
                          Owner {incident.owner}.{" "}
                          {incident.follow_up_due !== null &&
                            (incident.overdue
                              ? `The follow up was due on ${formatDay(incident.follow_up_due)}.`
                              : `Next follow up on ${formatDay(incident.follow_up_due)}.`)}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
            </section>
          )}

          {board.by_operator.length > 1 && (
            <section aria-labelledby="coverage-gaps">
              <h2 id="coverage-gaps">Coverage gaps</h2>
              {board.gaps.length === 0 ? (
                <Empty>Every account has a backup operator.</Empty>
              ) : (
                <>
                  <p className="muted section__note">
                    {formatCount(board.gaps.length)}{" "}
                    {board.gaps.length === 1 ? "account has" : "accounts have"} no backup. If
                    the owner is out, nobody posts.
                  </p>
                  <TableWrap label="Coverage gaps">
                    <table className="table">
                      <thead>
                        <tr>
                          <th scope="col">Account</th>
                          <th scope="col">Platform</th>
                          <th scope="col">Only owner</th>
                        </tr>
                      </thead>
                      <tbody>
                        {board.gaps.map((gap) => (
                          <tr key={gap.account_id}>
                            <th scope="row" className="mono">
                              {gap.handle}
                            </th>
                            <td>{label(gap.platform)}</td>
                            <td>{gap.owner}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </TableWrap>
                </>
              )}
            </section>
          )}
        </div>
      </div>

      <h2 className="listhead">Posts by account and format</h2>
      <div className="tabs" role="group" aria-label="What to show">
        {SHOWS.map((option) => (
          <button
            key={option.value}
            type="button"
            className={`tab${current === option.value ? " tab--here" : ""}`}
            aria-pressed={current === option.value}
            onClick={() => setShow(option.value)}
          >
            {option.name}
            <span className="tab__count mono">{formatCount(count(option.value))}</span>
          </button>
        ))}
        <span className="tabs__aside">
          <Lamp kind={CADENCE_LAMP.done} wordHidden />
          <span className="mono">{formatCount(count("done"))}</span> done today
        </span>
      </div>

      <div className="filters">
        {board.by_operator.length > 1 && (
          <label className="field field--inline">
            <span>Operator</span>
            <select value={operator} onChange={(event) => setOperator(event.target.value)}>
              <option value="">All operators</option>
              {board.by_operator.map((load) => (
                <option key={load.person_id} value={load.person_id}>
                  {load.name}
                </option>
              ))}
            </select>
          </label>
        )}
        <label className="field field--inline">
          <span>Platform</span>
          <select value={platform} onChange={(event) => setPlatform(event.target.value)}>
            <option value="">All platforms</option>
            {(meta.data?.platforms ?? []).map((name) => (
              <option key={name} value={name}>
                {label(name)}
              </option>
            ))}
          </select>
        </label>
        <span className="filters__count muted" role="status">
          {formatCount(rows.length)} {rows.length === 1 ? "row" : "rows"}
        </span>
      </div>

      {rows.length === 0 ? (
        <Empty>
          {lists[current].length === 0
            ? NOTHING[current]
            : "Nothing matches these filters. Clear the operator or the platform to see more."}
        </Empty>
      ) : (
        <TableWrap label="Posts by account and format">
          <table className="table">
            <caption className="sr-only">
              {SHOWS.find((option) => option.value === current)?.name}, by account and format
            </caption>
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Platform</th>
                <th scope="col" className="wide">
                  Creator
                </th>
                <th scope="col" className="wide">
                  Format
                </th>
                <th scope="col" className="num">
                  Out of plan
                </th>
                <th scope="col">State</th>
                <th scope="col" className="wide">
                  Why
                </th>
                <th scope="col" className="wide">
                  Owner
                </th>
                <th scope="col" className="wide">
                  Backup
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((item) => (
                <tr key={`${item.account_id}:${item.format}:${item.day}`}>
                  <th scope="row" className="mono">
                    {item.handle}
                  </th>
                  <td>{label(item.platform)}</td>
                  <td className="wide">
                    <Link to={`/creators/${item.creator_id}`}>{item.creator}</Link>
                  </td>
                  <td className="wide">{label(item.format)}</td>
                  <td className="num mono">
                    {item.published} of {item.planned}
                  </td>
                  <td>
                    <Lamp kind={CADENCE_LAMP[item.state]} />
                  </td>
                  <td className="wide">{item.reason}</td>
                  <td className="wide">{item.owner}</td>
                  <td className="wide">
                    {item.backup ?? <span className="warn">No backup</span>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      )}

      <p className="muted pagefoot">
        A post counts as missed only when the day is over and the posting data is fresh. Missed
        rows are for {formatDay(board.yesterday)}.
      </p>
    </>
  );
}
