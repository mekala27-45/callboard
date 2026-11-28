import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { AlertOut } from "../api/types";
import { me, today } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

const ALERT: AlertOut = {
  id: 7,
  rule: "integration_reconnect",
  title: "YouTube needs to be reconnected",
  severity: "high",
  state: "open",
  subject: "youtube",
  detail: { integration: "youtube" },
  opened_at: "2026-11-28T20:43:00Z",
  acknowledged_at: null,
  acknowledged_by: null,
  resolved_at: null,
  resolved_by: null,
  owner: "Dana Whitlock",
  backup: "Avery Lindholm",
  runbook: "integration-reconnect",
  seconds_to_acknowledge: null,
  seconds_to_resolve: null,
};

const RUNBOOK = {
  key: "integration-reconnect",
  title: "An integration needs to be reconnected",
  markdown:
    "# An integration needs to be reconnected\n\n## Fix\n\n1. On the Systems page, press Reconnect on the integration.\n",
};

describe("the alerts page", () => {
  it("shows an open alert with its owner, its backup and a way to its runbook", async () => {
    serve({ "GET /api/alerts": [ALERT], "GET /api/runbooks/integration-reconnect": RUNBOOK });
    renderApp("/alerts");
    const row = (await screen.findByRole("rowheader", { name: /YouTube needs to be reconnected/ }))
      .closest("tr") as HTMLElement;
    expect(within(row).getByText("High")).toBeInTheDocument();
    expect(within(row).getByText("Open")).toBeInTheDocument();
    expect(within(row).getByText("Dana Whitlock")).toBeInTheDocument();
    expect(within(row).getByText("Backup Avery Lindholm")).toBeInTheDocument();
    // The count of open alerts sits on the navigation link, on every page.
    expect(screen.getByRole("link", { name: /Alerts/ })).toHaveTextContent("1 open");

    await userEvent.click(within(row).getByRole("link", { name: "Open the runbook" }));
    expect(
      await screen.findByRole("heading", { level: 1, name: RUNBOOK.title }),
    ).toBeInTheDocument();
    expect(screen.getByText(/press Reconnect on the integration/)).toBeInTheDocument();
  });

  it("acknowledges an alert and says that it stays open until its condition clears", async () => {
    let acknowledged = false;
    const calls = serve({
      "GET /api/alerts": () =>
        acknowledged
          ? [
              {
                ...ALERT,
                state: "acknowledged",
                acknowledged_at: "2026-11-28T20:45:00Z",
                acknowledged_by: "Avery Lindholm",
                seconds_to_acknowledge: 120,
              },
            ]
          : [ALERT],
      "POST /api/alerts/7/acknowledge": () => {
        acknowledged = true;
        return { ...ALERT, state: "acknowledged" };
      },
    });
    renderApp("/alerts");
    await userEvent.click(await screen.findByRole("button", { name: "Acknowledge" }));
    expect(
      await screen.findByText(
        "Acknowledged: YouTube needs to be reconnected. It stays open until its condition clears.",
      ),
    ).toBeInTheDocument();
    expect(await screen.findByText("after 2 min")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Acknowledge" })).not.toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST")).toHaveLength(1);
  });

  it("lets a role that may only acknowledge do no more than that", async () => {
    serve({
      "GET /api/alerts": [ALERT],
      "GET /api/session": {
        ...me,
        role: "finance",
        permissions: ["view_portfolio", "ack_alert"],
      },
    });
    renderApp("/alerts");
    expect(await screen.findByRole("button", { name: "Acknowledge" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Resolve by hand" })).not.toBeInTheDocument();
  });

  it("says that nothing needs a person when no alert is open", async () => {
    serve({ "GET /api/alerts": [] });
    renderApp("/alerts");
    expect(
      await screen.findByText("No alert is open. Nothing needs a person right now."),
    ).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Alerts" })).not.toHaveTextContent("open");
  });

  it("links an alert on the board for today to its runbook", async () => {
    const board = {
      ...today,
      alerts: [
        {
          id: 7,
          title: ALERT.title,
          severity: "high",
          state: "open",
          opened_at: ALERT.opened_at,
          owner: ALERT.owner,
          runbook: ALERT.runbook,
        },
      ],
    };
    serve({ "GET /api/today": board, "GET /api/alerts": [ALERT] });
    renderApp("/");
    const item = (await screen.findByText(ALERT.title)).closest("li") as HTMLElement;
    expect(within(item).getByText(/Owner Dana Whitlock/)).toBeInTheDocument();
    expect(within(item).getByRole("link", { name: "Open the runbook" })).toHaveAttribute(
      "href",
      "/runbooks/integration-reconnect",
    );
  });
});
