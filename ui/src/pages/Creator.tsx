import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Link, useParams } from "react-router";

import { api, ApiError } from "../api/client";
import type { BreakOut, CreatorDetail, Done, Figure, Series, Status } from "../api/types";
import { can, useSession } from "../app/session";
import { Trend, weakest, type TrendSeries } from "../charts/Trend";
import {
  formatAgo,
  formatCount,
  formatDay,
  formatDayWithYear,
  formatMoney,
  formatPercent,
  formatRange,
  formatTime,
  label,
} from "../lib/format";
import { useParam } from "../lib/params";
import { FigureCell } from "../ui/Figure";
import { Lamp, STATUS_LAMP, stateLamp } from "../ui/Lamp";
import { LampKey } from "../ui/LampKey";
import { useNotice } from "../ui/Notice";
import { PageHead } from "../ui/PageHead";
import { TableWrap } from "../ui/TableWrap";
import { PeriodPicker } from "../ui/PeriodPicker";
import { Empty, ErrorNote, Loading } from "../ui/states";

const HEADLINE: { key: string; name: string }[] = [
  { key: "followers", name: "Followers" },
  { key: "views", name: "Views" },
  { key: "link_clicks", name: "Link clicks" },
  { key: "new_subscribers", name: "New subscribers" },
  { key: "gross_revenue", name: "Gross revenue" },
  { key: "net_revenue", name: "Net revenue" },
];

function seriesOf(all: Series[], key: string, name: string, slot: 1 | 2): TrendSeries | null {
  const found = all.find((series) => series.metric === key);
  return found ? { key, name, slot, points: found.points } : null;
}

function present<T>(value: T | null): value is T {
  return value !== null;
}

/**
 * A rate between two figures is only as good as the weaker of them. It carries that status
 * and names both of its inputs, so it never looks more certain than they are.
 */
function Rate({ part, whole, text }: { part: Figure; whole: Figure; text: string }) {
  const status: Status = weakest([part.status, whole.status]);
  const known = part.value !== null && whole.value !== null && whole.value !== 0;
  return (
    <p className="funnel__rate">
      <Lamp kind={STATUS_LAMP[status]} wordHidden />
      <span>
        <span className="mono">
          {known ? formatPercent(part.value ?? 0, whole.value ?? 0) : "no data"}
        </span>{" "}
        {text}
      </span>
    </p>
  );
}

export function CreatorPage() {
  const { creatorId = "" } = useParams();
  const [first] = useParam("first");
  const [last] = useParam("last");
  const session = useSession();
  const detail = useQuery({
    queryKey: ["creator", creatorId, first, last],
    queryFn: () => api.get<CreatorDetail>(`/api/creators/${creatorId}`, { first, last }),
    placeholderData: keepPreviousData,
  });

  if (detail.isPending) return <Loading what="the creator" />;
  if (detail.isError) {
    const gone = detail.error instanceof ApiError && detail.error.status === 404;
    return (
      <>
        <PageHead title={gone ? "No such creator" : "Creator"} />
        {gone ? (
          <p>
            There is no creator at this address, or it is not one of yours.{" "}
            <Link to="/portfolio">Open the portfolio</Link>
          </p>
        ) : (
          <ErrorNote error={detail.error} doing="load the creator" />
        )}
      </>
    );
  }

  const data = detail.data;
  const creator = data.creator;
  const figures = data.figures;
  const now = new Date();
  const zone = data.timezone;
  const reach: { series: TrendSeries | null; title: string; fromZero: boolean }[] = [
    { series: seriesOf(data.series, "followers", "Followers", 1), title: "Followers", fromZero: false },
    { series: seriesOf(data.series, "views", "Views", 1), title: "Views per day", fromZero: true },
    {
      series: seriesOf(data.series, "link_clicks", "Link clicks", 1),
      title: "Link clicks per day",
      fromZero: true,
    },
    {
      series: seriesOf(data.series, "new_subscribers", "New subscribers", 1),
      title: "New subscribers per day",
      fromZero: true,
    },
  ];
  const money = [
    seriesOf(data.series, "gross_revenue", "Gross", 1),
    seriesOf(data.series, "net_revenue", "Net", 2),
  ].filter(present);
  const views = figures.views;
  const clicks = figures.link_clicks;
  const subscribers = figures.new_subscribers;
  const net = figures.net_revenue;

  return (
    <>
      <PageHead title={creator.display_name}>
        {label(creator.niche)}
        {creator.is_sandbox ? ", sandbox creator" : ""}. Managed by {creator.manager}. With the
        agency since {formatDayWithYear(data.start_date)}.
        {data.commission_bps !== null &&
          ` Agency commission ${(data.commission_bps / 100).toFixed(0)} percent of net.`}
      </PageHead>

      <div className="filters">
        <PeriodPicker first={data.first} last={data.last} />
        <span className="filters__count muted">
          {formatRange(data.first, data.last)}, {zone}
        </span>
      </div>

      <section aria-labelledby="headline">
        <h2 id="headline" className="sr-only">
          Figures for the period
        </h2>
        <dl className={`tiles${detail.isPlaceholderData ? " tablewrap--waiting" : ""}`}>
          {HEADLINE.map((item) => {
            const figure = figures[item.key];
            if (!figure) return null;
            return (
              <div key={item.key} className="tile">
                <dt>{item.name}</dt>
                <dd>
                  <FigureCell figure={figure} name={item.name} showExcluded />
                </dd>
              </div>
            );
          })}
        </dl>
      </section>

      <section aria-labelledby="trends">
        <h2 id="trends">Trends</h2>
        <p className="muted section__note">
          One point per day. A day that is not verified is drawn hollow. A day with no figure
          leaves a gap in the line.
        </p>
        <div className="trends">
          {reach.map(
            (chart) =>
              chart.series && (
                <Trend
                  key={chart.series.key}
                  title={chart.title}
                  note={`A count. Days in ${zone}.`}
                  unit="count"
                  series={[chart.series]}
                  fromZero={chart.fromZero}
                />
              ),
          )}
          {money.length > 0 && (
            <Trend
              title="Revenue per day"
              note={`US dollars. Gross is what fans paid. Net is after the platform fee. Days in ${zone}.`}
              unit="usd_cents"
              series={money}
            />
          )}
        </div>
      </section>

      {views && clicks && subscribers && (
        <section aria-labelledby="funnel">
          <h2 id="funnel">From views to revenue</h2>
          <ol className="funnel">
            <li>
              <span className="funnel__name">Views</span>
              <FigureCell figure={views} name="Views" />
            </li>
            <li>
              <span className="funnel__name">Link clicks</span>
              <FigureCell figure={clicks} name="Link clicks" />
              <Rate part={clicks} whole={views} text="of views" />
            </li>
            <li>
              <span className="funnel__name">New subscribers</span>
              <FigureCell figure={subscribers} name="New subscribers" />
              <Rate part={subscribers} whole={clicks} text="of link clicks" />
            </li>
            {net && (
              <li>
                <span className="funnel__name">Net revenue</span>
                <FigureCell figure={net} name="Net revenue" />
                <p className="funnel__rate muted">All revenue types, not only new subscribers.</p>
              </li>
            )}
          </ol>
        </section>
      )}

      {data.shows_revenue && (
        <section aria-labelledby="by-type">
          <h2 id="by-type">Revenue by type</h2>
          {data.by_type.length === 0 ? (
            <Empty>No revenue event falls in this period.</Empty>
          ) : (
            <TableWrap label="Revenue by type">
              <table className="table table--figures">
                <thead>
                  <tr>
                    <th scope="col">Type</th>
                    <th scope="col" className="num">
                      Events
                    </th>
                    <th scope="col" className="num">
                      Gross
                    </th>
                    <th scope="col" className="num">
                      Net
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {data.by_type.map((row) => (
                    <tr key={row.type}>
                      <th scope="row">{label(row.type)}</th>
                      <td className="num">
                        <FigureCell figure={row.events} name={`${label(row.type)}, events`} />
                      </td>
                      <td className="num">
                        <FigureCell figure={row.gross} name={`${label(row.type)}, gross`} />
                      </td>
                      <td className="num">
                        <FigureCell figure={row.net} name={`${label(row.type)}, net`} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </TableWrap>
          )}
        </section>
      )}

      {data.shows_revenue && (
        <section aria-labelledby="reconciliation">
          <h2 id="reconciliation">Reconciliation by day</h2>
          <p className="muted section__note">
            Our events against the statement of the subscription platform, gross. A day is
            verified only when the ids, the amounts and the net all match.
          </p>
          <TableWrap label="Reconciliation by day">
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Day</th>
                  <th scope="col">Status</th>
                  <th scope="col" className="num">
                    Our events
                  </th>
                  <th scope="col" className="num">
                    Our gross
                  </th>
                  <th scope="col" className="num">
                    Statement events
                  </th>
                  <th scope="col" className="num">
                    Statement gross
                  </th>
                  <th scope="col" className="wide">
                    Statement received
                  </th>
                  <th scope="col" className="wide">
                    Why
                  </th>
                </tr>
              </thead>
              <tbody>
                {data.reconciliation.map((day) => (
                  <ReconRows
                    key={day.day}
                    day={day}
                    now={now}
                    mayRetry={can(session.data, "retry_repair")}
                    creatorId={creatorId}
                  />
                ))}
              </tbody>
            </table>
          </TableWrap>
        </section>
      )}

      <section aria-labelledby="accounts">
        <h2 id="accounts">Accounts</h2>
        <TableWrap label="Accounts">
          <table className="table">
            <thead>
              <tr>
                <th scope="col">Account</th>
                <th scope="col">Owner</th>
                <th scope="col" className="wide">
                  Backup
                </th>
                <th scope="col">Access</th>
                <th scope="col">Health</th>
                <th scope="col" className="num">
                  Posted in 7 days
                </th>
                <th scope="col" className="wide">
                  Posting data through
                </th>
              </tr>
            </thead>
            <tbody>
              {data.accounts.map((account) => (
                <tr key={account.id}>
                  <th scope="row">
                    <span className="mono">{account.handle}</span>
                    <span className="cell__sub">
                      {label(account.platform)}
                      {account.is_primary ? ", primary" : ""}
                    </span>
                  </th>
                  <td>{account.owner}</td>
                  <td className="wide">
                    {account.backup ?? <span className="warn">No backup</span>}
                  </td>
                  <td>
                    <Lamp kind={stateLamp(account.access_state)} />
                  </td>
                  <td>
                    <Lamp kind={stateLamp(account.health_state)} />
                  </td>
                  <td className="num mono">
                    {formatCount(account.published_7d)} of {formatCount(account.planned_7d)}
                    {account.unconfirmed_7d > 0 && (
                      <span className="cell__sub">
                        {formatCount(account.unconfirmed_7d)} cannot be confirmed
                      </span>
                    )}
                  </td>
                  <td className="wide">
                    {account.data_through === null
                      ? "Never pulled"
                      : `${formatTime(account.data_through)}, ${formatAgo(account.data_through, now)}`}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </TableWrap>
      </section>

      <LampKey />
    </>
  );
}

interface ReconRowsProps {
  day: CreatorDetail["reconciliation"][number];
  now: Date;
  mayRetry: boolean;
  creatorId: string;
}

function ReconRows({ day, now, mayRetry, creatorId }: ReconRowsProps) {
  const status = day.status as Status;
  return (
    <>
      <tr className={status === "verified" ? undefined : `row--${status}`}>
        <th scope="row">{formatDay(day.day)}</th>
        <td>
          <Lamp kind={STATUS_LAMP[status] ?? STATUS_LAMP.unverified} />
          {day.restated_at !== null && <span className="cell__sub">Restated</span>}
        </td>
        <td className="num mono">{formatCount(day.events)}</td>
        <td className="num mono">{formatMoney(day.event_gross)}</td>
        <td className="num mono">
          {day.statement_events === null ? "none" : formatCount(day.statement_events)}
        </td>
        <td className="num mono">
          {day.statement_gross === null ? "none" : formatMoney(day.statement_gross)}
        </td>
        <td className="wide">
          {day.statement_received_at === null
            ? "Not in yet"
            : `${formatTime(day.statement_received_at)}, ${formatAgo(day.statement_received_at, now)}`}
        </td>
        <td className="wide">{day.reason}</td>
      </tr>
      {day.breaks.map((item) => (
        <BreakRow key={item.id} item={item} mayRetry={mayRetry} creatorId={creatorId} />
      ))}
    </>
  );
}

function BreakRow({
  item,
  mayRetry,
  creatorId,
}: {
  item: BreakOut;
  mayRetry: boolean;
  creatorId: string;
}) {
  const queryClient = useQueryClient();
  const notice = useNotice();
  const retry = useMutation({
    mutationFn: () => api.post<Done>(`/api/breaks/${item.id}/retry`),
    onSuccess: (done) => {
      notice.say(done.message, !done.ok);
      void queryClient.invalidateQueries({ queryKey: ["creator", creatorId] });
    },
    onError: (error) => notice.say(error.message, true),
  });
  const parts = [
    item.missing_ids.length > 0 && `${formatCount(item.missing_ids.length)} on the statement and not with us`,
    item.extra_ids.length > 0 && `${formatCount(item.extra_ids.length)} with us and not on the statement`,
    item.amount_diffs.length > 0 && `${formatCount(item.amount_diffs.length)} with another amount`,
  ].filter((part): part is string => typeof part === "string");
  return (
    <tr className="row--break">
      <td colSpan={8}>
        <div className="break">
          <Lamp kind={stateLamp(item.state)} tag />
          <span>
            Break in {label(item.cell)}: {parts.length > 0 ? parts.join(", ") : "amounts differ"}.
            {item.repair_attempts > 0 &&
              ` Asked the platform to send again ${item.repair_attempts} ${item.repair_attempts === 1 ? "time" : "times"}.`}
            {item.missing_ids.length > 0 && (
              <span className="cell__sub mono">{item.missing_ids.slice(0, 6).join(" ")}</span>
            )}
          </span>
          {mayRetry && item.state === "failed" && (
            <button
              type="button"
              className="button"
              disabled={retry.isPending}
              onClick={() => retry.mutate()}
            >
              Ask the platform again
            </button>
          )}
        </div>
      </td>
    </tr>
  );
}
