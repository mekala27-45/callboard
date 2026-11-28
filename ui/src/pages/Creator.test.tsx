import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { trendRows, weakest } from "../charts/Trend";
import { clone, creator, figure, me } from "../test/fixtures";
import { refuse, renderApp, serve } from "../test/render";

describe("the creator page", () => {
  it("gives every chart a table that needs no hover and names its time zone", async () => {
    serve({ "GET /api/creators/1": creator });
    renderApp("/creators/1");
    expect(await screen.findByRole("heading", { name: "Mara Ellison" })).toBeVisible();

    const chart = screen.getByRole("figure", { name: "Revenue per day" });
    expect(chart).toHaveTextContent(
      "US dollars. Gross is what fans paid. Net is after the platform fee. Days in America/New_York.",
    );
    await userEvent.click(within(chart).getByText("Show as a table"));
    const rows = within(chart).getAllByRole("row");
    expect(rows[0]).toHaveTextContent("DayGrossNetStatus");
    expect(rows).toHaveLength(1 + 3);
    expect(rows[1]).toHaveTextContent("21 November");
    expect(rows[1]).toHaveTextContent("Verified");
  });

  it("shows the reconciliation of each day against the statement", async () => {
    serve({ "GET /api/creators/1": creator });
    renderApp("/creators/1");
    const heading = await screen.findByRole("heading", { name: "Reconciliation by day" });
    const section = heading.closest("section") as HTMLElement;
    const day = creator.reconciliation[0];
    const row = within(section).getAllByRole("row")[1] as HTMLElement;
    expect(row).toHaveTextContent("27 November");
    expect(row).toHaveTextContent("Verified");
    expect(row).toHaveTextContent(String(day?.events));
    expect(row).toHaveTextContent("Events match the statement.");
  });

  it("lists a break under its day and lets finance ask the platform again", async () => {
    const broken = clone(creator);
    const day = broken.reconciliation[0];
    if (!day) throw new Error("the fixture has no reconciliation day");
    day.status = "mismatch";
    day.reason = "Events and the statement differ: 1 missing, 0 extra, 0 with another amount.";
    day.breaks = [
      {
        id: 12,
        kind: "revenue",
        day: day.day,
        cell: "tip",
        state: "failed",
        missing_ids: ["ev_000123"],
        extra_ids: [],
        amount_diffs: [],
        opened_at: "2026-11-28T09:00:00Z",
        closed_at: null,
        repair_attempts: 3,
      },
    ];
    const calls = serve({
      "GET /api/creators/1": broken,
      "POST /api/breaks/12/retry": { ok: true, message: "Asked again. The break is open." },
    });
    renderApp("/creators/1");
    const note = await screen.findByText(/Break in Tip: 1 on the statement and not with us\./);
    expect(note).toHaveTextContent("Asked the platform to send again 3 times.");
    expect(note).toHaveTextContent("ev_000123");
    await userEvent.click(screen.getByRole("button", { name: "Ask the platform again" }));
    expect(await screen.findByText("Asked again. The break is open.")).toBeInTheDocument();
    expect(calls.some((call) => call.method === "POST" && call.path === "/api/breaks/12/retry"))
      .toBe(true);
  });

  it("hides revenue from a role that may not see it", async () => {
    const reach = clone(creator);
    reach.shows_revenue = false;
    reach.commission_bps = null;
    reach.by_type = [];
    reach.reconciliation = [];
    reach.series = reach.series.filter((series) => !series.metric.endsWith("revenue"));
    delete reach.figures.gross_revenue;
    delete reach.figures.net_revenue;
    serve({
      "GET /api/creators/1": reach,
      "GET /api/session": { ...me, role: "operator", permissions: ["view_today", "view_creator"] },
    });
    renderApp("/creators/1");
    await screen.findByRole("heading", { name: "Mara Ellison" });
    expect(screen.queryByRole("heading", { name: "Revenue by type" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Reconciliation by day" })).not.toBeInTheDocument();
    expect(screen.queryByRole("figure", { name: "Revenue per day" })).not.toBeInTheDocument();
    expect(screen.queryByText(/commission/)).not.toBeInTheDocument();
    expect(screen.getByRole("figure", { name: "Views per day" })).toBeInTheDocument();
  });

  it("says so plainly when the creator is not one of yours", async () => {
    serve({
      "GET /api/creators/99": () =>
        refuse(404, "not_found", "Nothing here, or nothing you can open."),
    });
    renderApp("/creators/99");
    expect(await screen.findByRole("heading", { name: "No such creator" })).toBeVisible();
    expect(screen.getByRole("link", { name: "Open the portfolio" })).toHaveAttribute(
      "href",
      "/portfolio",
    );
  });
});

describe("the data behind a trend", () => {
  it("keeps a day with no value as a gap and never fills it in", () => {
    const rows = trendRows([
      {
        key: "views",
        name: "Views",
        slot: 1,
        points: [
          { day: "2026-11-22", figure: figure({ value: 30, unit: "count" }) },
          { day: "2026-11-21", figure: figure({ value: 10, unit: "count" }) },
          {
            day: "2026-11-23",
            figure: figure({ value: null, status: "unverified", reason: "Nothing pulled yet." }),
          },
        ],
      },
    ]);
    expect(rows.map((row) => row.day)).toEqual(["2026-11-21", "2026-11-22", "2026-11-23"]);
    expect(rows.map((row) => row.views)).toEqual([10, 30, null]);
    expect(rows[2]?.["views:status"]).toBe("unverified");
  });

  it("gives a rate the weaker status of its two figures", () => {
    expect(weakest(["verified", "verified"])).toBe("verified");
    expect(weakest(["verified", "stale"])).toBe("stale");
    expect(weakest(["unverified", "stale"])).toBe("unverified");
    expect(weakest(["mismatch", "unverified", "verified"])).toBe("mismatch");
  });
});
