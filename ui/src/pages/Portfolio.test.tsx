import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clone, figure, me, portfolio } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

function creatorOrder(): string[] {
  const table = screen.getByRole("table", { name: /Roll up by creator/ });
  return within(table)
    .getAllByRole("rowheader")
    .slice(1) // the first row header is the total
    .map((cell) => cell.textContent ?? "");
}

describe("the portfolio", () => {
  it("leads with the total and draws every number as a figure with its status", async () => {
    serve({ "GET /api/portfolio": portfolio });
    renderApp("/portfolio");
    const table = await screen.findByRole("table", { name: /Roll up by creator/ });
    const rows = within(table).getAllByRole("row");
    expect(rows[1]).toHaveTextContent("All 3 creators");
    // Five figures per row, for the total and for each of the three creators.
    expect(within(table).getAllByRole("button", { name: /verified\./ })).toHaveLength(5 * 4);
    expect(
      within(table).getByRole("button", { name: /^Net revenue, total: \$34,734\.51, verified/ }),
    ).toBeInTheDocument();
    expect(screen.getByText(/accounts reported/)).toHaveTextContent(
      "Followers for 27 November: 200 of 200 accounts reported.",
    );
  });

  it("says in the total row what the total leaves out", async () => {
    const partial = clone(portfolio);
    partial.totals.net_revenue = figure({
      status: "unverified",
      reason: "Leaves out 21 of 63 cells. The statement for 27 November is late.",
      cells: 63,
      excluded: 21,
      exclusions: [
        { status: "unverified", cells: 21, reason: "The statement for 27 November is late." },
      ],
      estimate: 4000000,
    });
    serve({ "GET /api/portfolio": partial });
    renderApp("/portfolio");
    expect(await screen.findByText("leaves out 21 of 63 cells")).toBeInTheDocument();
  });

  it("sorts by a column and keeps the sort in the address", async () => {
    serve({ "GET /api/portfolio": portfolio });
    renderApp("/portfolio");
    await screen.findByRole("table", { name: /Roll up by creator/ });
    const byName = [...portfolio.rows].map((row) => row.display_name).sort();
    expect(creatorOrder()).toEqual(byName);

    await userEvent.click(screen.getByRole("button", { name: "Net revenue" }));
    const byNet = [...portfolio.rows]
      .sort((a, b) => (b.figures.net_revenue?.value ?? 0) - (a.figures.net_revenue?.value ?? 0))
      .map((row) => row.display_name);
    expect(creatorOrder()).toEqual(byNet);
    expect(screen.getByTestId("address")).toHaveTextContent("sort=net_revenue&dir=desc");
    expect(screen.getByRole("columnheader", { name: "Net revenue" })).toHaveAttribute(
      "aria-sort",
      "descending",
    );
  });

  it("asks the service again when a filter changes, with the filter in the address", async () => {
    const calls = serve({ "GET /api/portfolio": portfolio });
    renderApp("/portfolio");
    await screen.findByRole("table", { name: /Roll up by creator/ });
    await userEvent.selectOptions(screen.getByLabelText("Manager"), "4");
    await userEvent.click(screen.getByRole("button", { name: "Last 28 days" }));

    expect(screen.getByTestId("address")).toHaveTextContent(
      "/portfolio?manager=4&first=2026-10-31&last=2026-11-27",
    );
    const asked = calls.filter((call) => call.path.startsWith("/api/portfolio")).at(-1);
    expect(asked?.path).toBe("/api/portfolio?first=2026-10-31&last=2026-11-27&manager_id=4");
  });

  it("draws no revenue column for a role that may not see revenue", async () => {
    const reach = clone(portfolio);
    delete reach.totals.net_revenue;
    delete reach.totals.gross_revenue;
    for (const row of reach.rows) {
      delete row.figures.net_revenue;
      delete row.figures.gross_revenue;
    }
    serve({
      "GET /api/portfolio": reach,
      "GET /api/session": { ...me, permissions: ["view_portfolio", "view_creator"] },
    });
    renderApp("/portfolio");
    await screen.findByRole("table", { name: /Roll up by creator/ });
    expect(screen.queryByRole("columnheader", { name: "Net revenue" })).not.toBeInTheDocument();
    expect(screen.getByRole("columnheader", { name: "Views" })).toBeInTheDocument();
  });

  it("lists the accounts that did not report, with the reason for each", async () => {
    const gap = clone(portfolio);
    gap.coverage = {
      day: "2026-11-27",
      reported: 199,
      total: 200,
      missing: [
        {
          account_id: 7,
          handle: "mara.fitness_demo",
          platform: "youtube",
          creator: "Mara Ellison",
          status: "unverified",
          reason: "Nothing has been pulled for this day yet.",
        },
      ],
    };
    serve({ "GET /api/portfolio": gap });
    renderApp("/portfolio");
    expect(await screen.findByText(/accounts reported/)).toHaveTextContent("199 of 200");
    await userEvent.click(screen.getByText("Show the 1 that did not"));
    expect(screen.getByText("mara.fitness_demo")).toBeVisible();
    expect(screen.getByText(/Nothing has been pulled for this day yet\./)).toBeVisible();
  });
});
