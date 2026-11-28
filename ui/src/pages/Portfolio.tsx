import { keepPreviousData, useQuery } from "@tanstack/react-query";
import {
  createColumnHelper,
  createSortedRowModel,
  rowSortingFeature,
  tableFeatures,
  useTable,
  type SortingState,
} from "@tanstack/react-table";
import { useMemo } from "react";
import { Link } from "react-router";

import { api } from "../api/client";
import type { Figure, Portfolio, PortfolioRow } from "../api/types";
import { useMeta } from "../app/session";
import { formatCount, formatDay, formatRange, label } from "../lib/format";
import { useParam, useSetParams } from "../lib/params";
import { FigureCell } from "../ui/Figure";
import { Lamp, STATUS_LAMP, stateLamp } from "../ui/Lamp";
import { LampKey } from "../ui/LampKey";
import { PageHead } from "../ui/PageHead";
import { TableWrap } from "../ui/TableWrap";
import { PeriodPicker } from "../ui/PeriodPicker";
import { Empty, ErrorNote, Loading } from "../ui/states";

/** The figures of the roll up, in the order they are read: reach, then money. */
const METRICS: { key: string; name: string }[] = [
  { key: "followers", name: "Followers" },
  { key: "views", name: "Views" },
  { key: "link_clicks", name: "Link clicks" },
  { key: "new_subscribers", name: "New subscribers" },
  { key: "net_revenue", name: "Net revenue" },
];

const features = tableFeatures({
  rowSortingFeature,
  sortedRowModel: createSortedRowModel(),
});
const helper = createColumnHelper<typeof features, PortfolioRow>();
const NO_ROWS: PortfolioRow[] = [];

const TEXT_COLUMNS = ["name", "niche", "manager"];

/** A small triangle that points the way the column is sorted. Empty when it is not. */
function SortMark({ direction }: { direction: false | "asc" | "desc" }) {
  return (
    <svg className="sort__mark" viewBox="0 0 8 8" aria-hidden="true">
      {direction === "asc" && <path d="M4 1 7.5 7h-7Z" fill="currentColor" />}
      {direction === "desc" && <path d="M4 7 .5 1h7Z" fill="currentColor" />}
    </svg>
  );
}

function sortLabel(direction: false | "asc" | "desc"): "ascending" | "descending" | "none" {
  if (direction === "asc") return "ascending";
  return direction === "desc" ? "descending" : "none";
}

export function PortfolioPage() {
  const meta = useMeta();
  const [first] = useParam("first");
  const [last] = useParam("last");
  const [manager, setManager] = useParam("manager");
  const [platform, setPlatform] = useParam("platform");
  const [sort] = useParam("sort", "name");
  const [dir] = useParam("dir", "asc");
  const [estimates, setEstimates] = useParam("estimates");
  const setParams = useSetParams();

  const portfolio = useQuery({
    queryKey: ["portfolio", first, last, manager, platform],
    queryFn: () =>
      api.get<Portfolio>("/api/portfolio", { first, last, manager_id: manager, platform }),
    placeholderData: keepPreviousData,
  });

  const data = portfolio.data;
  // A viewer who may not see revenue gets no revenue figures, so the column is not drawn.
  const shown = useMemo(
    () => METRICS.filter((metric) => data === undefined || metric.key in data.totals),
    [data],
  );
  const columns = useMemo(
    () =>
      helper.columns([
        helper.accessor("display_name", {
          id: "name",
          header: "Creator",
          sortFn: (a, b) => a.original.display_name.localeCompare(b.original.display_name),
        }),
        helper.accessor("niche", {
          id: "niche",
          header: "Niche",
          sortFn: (a, b) => a.original.niche.localeCompare(b.original.niche),
        }),
        helper.accessor("manager", {
          id: "manager",
          header: "Manager",
          sortFn: (a, b) => a.original.manager.localeCompare(b.original.manager),
        }),
        ...shown.map((metric) =>
          helper.accessor((row) => row.figures[metric.key]?.value ?? undefined, {
            id: metric.key,
            header: metric.name,
            sortUndefined: "last",
            sortDescFirst: true,
          }),
        ),
      ]),
    [shown],
  );
  const sorting: SortingState = useMemo(
    () => [{ id: sort, desc: dir === "desc" }],
    [sort, dir],
  );
  const table = useTable({
    features,
    columns,
    data: data?.rows ?? NO_ROWS,
    state: { sorting },
    enableSortingRemoval: false,
    onSortingChange: (updater) => {
      const next = typeof updater === "function" ? updater(sorting) : updater;
      const head = next[0];
      if (head) setParams({ sort: head.id === "name" ? "" : head.id, dir: head.desc ? "desc" : "" });
    },
  });

  if (portfolio.isPending) return <Loading what="the portfolio" />;
  if (portfolio.isError) {
    return (
      <>
        <PageHead title="Portfolio" />
        <ErrorNote error={portfolio.error} doing="load the portfolio" />
        <p>
          <Link to="/portfolio">Clear the filters</Link>
        </p>
      </>
    );
  }
  if (data === undefined) return null;

  const coverage = data.coverage;
  const complete = coverage.reported === coverage.total;
  return (
    <>
      <PageHead title="Portfolio">
        {formatRange(data.first, data.last)}, {data.timezone}. Closed days only. A total counts
        verified cells and says what it leaves out.
      </PageHead>

      <div className="filters">
        <PeriodPicker first={data.first} last={data.last} />
        <label className="field field--inline">
          <span>Manager</span>
          <select value={manager} onChange={(event) => setManager(event.target.value)}>
            <option value="">All managers</option>
            {(meta.data?.managers ?? []).map((person) => (
              <option key={person.id} value={person.id}>
                {person.name}
              </option>
            ))}
          </select>
        </label>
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
        <label className="check">
          <input
            type="checkbox"
            checked={estimates === "1"}
            onChange={(event) => setEstimates(event.target.checked ? "1" : "")}
          />
          <span>Show estimates for what is left out</span>
        </label>
      </div>

      <div className={`callout${complete ? "" : " callout--unverified"}`}>
        <Lamp kind={complete ? STATUS_LAMP.verified : STATUS_LAMP.unverified} wordHidden />
        <span>
          Followers for {formatDay(coverage.day)}:{" "}
          <span className="mono">
            {formatCount(coverage.reported)} of {formatCount(coverage.total)}
          </span>{" "}
          accounts reported.
        </span>
        {!complete && (
          <details className="callout__more">
            <summary>
              Show the {formatCount(coverage.missing.length)} that did not
            </summary>
            <ul className="list">
              {coverage.missing.map((account) => (
                <li key={account.account_id}>
                  <Lamp kind={stateLamp(account.status)} tag />
                  <span>
                    <span className="mono">{account.handle}</span>
                    <span className="cell__sub">
                      {label(account.platform)}, {account.creator}. {account.reason}
                    </span>
                  </span>
                </li>
              ))}
            </ul>
          </details>
        )}
      </div>

      {data.rows.length === 0 ? (
        <Empty>No creator matches these filters. Choose another manager or platform.</Empty>
      ) : (
        <TableWrap label="The portfolio by creator" waiting={portfolio.isPlaceholderData}>
          <table className="table table--figures">
            <caption className="sr-only">
              Roll up by creator for {formatRange(data.first, data.last)}
            </caption>
            <thead>
              {table.getHeaderGroups().map((group) => (
                <tr key={group.id}>
                  {group.headers.map((header) => {
                    const sorted = header.column.getIsSorted();
                    const id = header.column.id;
                    const numeric = !TEXT_COLUMNS.includes(id);
                    const side = id === "niche" || id === "manager" ? "wide" : "";
                    return (
                      <th
                        key={header.id}
                        scope="col"
                        className={numeric ? "num" : side || undefined}
                        aria-sort={sortLabel(sorted)}
                      >
                        <button
                          type="button"
                          className="sort"
                          onClick={header.column.getToggleSortingHandler()}
                        >
                          <table.FlexRender header={header} />
                          <SortMark direction={sorted} />
                        </button>
                      </th>
                    );
                  })}
                </tr>
              ))}
            </thead>
            <tbody>
              <tr className="table__total">
                <th scope="row">All {formatCount(data.rows.length)} creators</th>
                <td className="wide" colSpan={2} />
                {shown.map((metric) => (
                  <td key={metric.key} className="num">
                    <TotalCell
                      figure={data.totals[metric.key]}
                      name={`${metric.name}, total`}
                      showEstimate={estimates === "1"}
                    />
                  </td>
                ))}
              </tr>
              {table.getRowModel().rows.map((row) => {
                const creator = row.original;
                return (
                  <tr key={creator.creator_id}>
                    <th scope="row" className="nowrap">
                      <Link to={`/creators/${creator.creator_id}`}>{creator.display_name}</Link>
                    </th>
                    <td className="wide">
                      {label(creator.niche)}
                      {creator.is_sandbox ? ", sandbox" : ""}
                    </td>
                    <td className="wide nowrap">{creator.manager}</td>
                    {shown.map((metric) => {
                      const figure = creator.figures[metric.key];
                      return (
                        <td key={metric.key} className="num">
                          {figure ? (
                            <FigureCell
                              figure={figure}
                              name={`${metric.name}, ${creator.display_name}`}
                              showEstimate={estimates === "1"}
                            />
                          ) : (
                            <span className="muted">no data</span>
                          )}
                        </td>
                      );
                    })}
                  </tr>
                );
              })}
            </tbody>
          </table>
        </TableWrap>
      )}

      <LampKey />
    </>
  );
}

interface TotalCellProps {
  figure: Figure | undefined;
  name: string;
  showEstimate: boolean;
}

function TotalCell({ figure, name, showEstimate }: TotalCellProps) {
  if (!figure) return <span className="muted">no data</span>;
  return <FigureCell figure={figure} name={name} showExcluded showEstimate={showEstimate} />;
}
