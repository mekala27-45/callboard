import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clone, me, reliability, scorecard, sheet } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

const page = {
  "GET /api/alerts": [],
  "GET /api/reports/scorecard": scorecard,
  "GET /api/reports/sheet": sheet,
  "GET /api/reports/reliability": reliability,
};

describe("the reports page", () => {
  it("offers the roll up as a workbook and as CSV, for the period that is chosen", async () => {
    serve(page);
    renderApp("/reports?first=2026-11-01&last=2026-11-27");
    expect(await screen.findByRole("heading", { name: "Reports" })).toBeVisible();
    expect(await screen.findByRole("link", { name: "Download the workbook" })).toHaveAttribute(
      "href",
      "/api/exports/portfolio?format=xlsx&first=2026-11-01&last=2026-11-27",
    );
    expect(screen.getByRole("link", { name: "Download the provenance as CSV" })).toHaveAttribute(
      "href",
      "/api/exports/portfolio?format=csv&sheet=provenance&first=2026-11-01&last=2026-11-27",
    );
  });

  it("shows a line per account manager with each number as a figure", async () => {
    serve(page);
    renderApp("/reports");
    const table = within(await screen.findByRole("table", { name: /Weekly scorecard/ }));
    const first = scorecard.cards[0];
    const row = table.getByRole("row", { name: new RegExp(first?.manager ?? "") });
    expect(row).toHaveTextContent(String(first?.creators));
    expect(
      within(row).getByRole("button", { name: new RegExp(`Net revenue, ${first?.manager}: .*verified`) }),
    ).toBeVisible();
  });

  it("says that the read back found no difference", async () => {
    serve(page);
    renderApp("/reports");
    const section = within(await screen.findByRole("region", { name: "The agency sheet" }));
    expect(await section.findByText("No difference")).toBeVisible();
    expect(section.getByText(/Every cell holds what was written\./)).toBeVisible();
    expect(section.getByRole("link", { name: "Download the sheet" })).toHaveAttribute(
      "href",
      "/api/exports/sheet",
    );
  });

  it("names every difference by tab and cell, with a way to the runbook", async () => {
    const edited = clone(sheet);
    edited.difference_count = 1;
    edited.differences = [
      { tab: "TikTok", cell: "C3", problem: "Written: 48000. Found: 53000." },
    ];
    serve({ ...page, "GET /api/reports/sheet": edited });
    renderApp("/reports");
    const section = within(await screen.findByRole("region", { name: "The agency sheet" }));
    expect(await section.findByText("1 difference")).toBeVisible();
    const row = section.getByRole("row", { name: /TikTok/ });
    expect(row).toHaveTextContent("C3");
    expect(row).toHaveTextContent("Written: 48000. Found: 53000.");
    expect(section.getByRole("link", { name: "Open the runbook" })).toHaveAttribute(
      "href",
      "/runbooks/sheet-drift",
    );
  });

  it("writes the sheet now and says what the service answered", async () => {
    const calls = serve({
      ...page,
      "POST /api/systems/schedules/sheet.sync/run": { ok: true, message: "Queued sheet.sync." },
    });
    renderApp("/reports");
    await userEvent.click(await screen.findByRole("button", { name: "Write the sheet now" }));
    expect(await screen.findByText("Queued sheet.sync.")).toBeVisible();
    expect(calls.some((c) => c.path === "/api/systems/schedules/sheet.sync/run")).toBe(true);
  });

  it("says when the sheet has never been written", async () => {
    const never = {
      ...clone(sheet),
      written_at: null,
      checked_at: null,
      first: null,
      last: null,
      tabs: {},
    };
    serve({ ...page, "GET /api/reports/sheet": never });
    renderApp("/reports");
    expect(await screen.findByText(/The sheet has not been written yet\./)).toBeVisible();
    expect(screen.queryByRole("link", { name: "Download the sheet" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Read it back now" })).toBeDisabled();
  });

  it("shows finance the exports and the sheet, and nothing about the system", async () => {
    const finance = {
      ...me,
      role: "finance",
      permissions: ["ack_alert", "export", "view_portfolio", "view_reports", "view_revenue"],
    };
    serve({ ...page, "GET /api/session": finance });
    renderApp("/reports");
    expect(await screen.findByRole("heading", { name: "The agency sheet" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: /Reliability/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Write the sheet now" })).not.toBeInTheDocument();
  });

  it("sums up a week of the system: alerts, failed runs, dead letters, the monitor", async () => {
    serve(page);
    renderApp("/reports");
    const table = within(await screen.findByRole("table", { name: "Alerts by rule" }));
    const line = reliability.alerts[0];
    const row = table.getByRole("row", { name: new RegExp(line?.name ?? "") });
    expect(row).toHaveTextContent(String(line?.opened));
    expect(screen.getByText(/The outside monitor has not reported in this time\./)).toBeVisible();
  });

  it("shows what the model cost today, and says when no key is set", async () => {
    const usage = {
      model: "claude-haiku-5-5",
      key_set: false,
      day: "2026-11-28",
      budget_cents: 50,
      spent_cents: "0.0360",
      percent: 0,
      calls_today: 3,
      notes_by_model: 1,
      notes_by_rules: 4,
      recent: [
        {
          at: "2026-11-28T20:43:05Z",
          purpose: "triage",
          subject: "alert:7",
          step: 3,
          outcome: "ok",
          error: null,
          input_tokens: 1900,
          output_tokens: 260,
          cost_cents: "0.032000",
        },
      ],
    };
    serve({ ...page, "GET /api/ai/usage": usage });
    renderApp("/reports");
    const section = within(await screen.findByRole("region", { name: "The model" }));
    expect(await section.findByText(/Not set on this deployment/)).toBeVisible();
    expect(section.getByText("0.0360")).toBeVisible();
    expect(section.getByText(/1 by the model, 4 from the rules/)).toBeVisible();
    const row = within(section.getByRole("table", { name: "The newest calls to the model" }));
    expect(row.getByText("alert:7")).toBeVisible();
    expect(row.getByText("1,900")).toBeVisible();
  });

  it("offers the morning report in its old shape, for the day it was written for", async () => {
    const morning = {
      day: "2026-11-27",
      written_at: "2026-11-28T12:30:00Z",
      creators: 20,
      total_cents: 612345,
      old_shape_until: "2026-12-12",
    };
    serve({ ...page, "GET /api/reports/morning": morning });
    renderApp("/reports");
    const section = within(
      await screen.findByRole("region", { name: "The morning report, in its old shape" }),
    );
    expect(await section.findByText(/20 creators/)).toBeVisible();
    expect(section.getByText("$6,123.45")).toBeVisible();
    expect(section.getByText(/written until 12 December 2026/)).toBeVisible();
    expect(section.getByRole("link", { name: "Download morning_report.csv" })).toHaveAttribute(
      "href",
      "/api/exports/morning-report",
    );
  });

  it("says when the morning report has not been written yet", async () => {
    const never = { day: null, written_at: null, creators: 0, total_cents: 0, old_shape_until: "2026-12-12" };
    serve({ ...page, "GET /api/reports/morning": never });
    renderApp("/reports");
    expect(await screen.findByText(/The morning report has not been written yet/)).toBeVisible();
    expect(screen.queryByRole("link", { name: "Download morning_report.csv" })).not.toBeInTheDocument();
  });
});

