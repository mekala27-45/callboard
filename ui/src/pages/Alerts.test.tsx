import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { AlertOut, TriageNote } from "../api/types";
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

const NOTE: TriageNote = {
  id: 3,
  alert_id: 7,
  created_at: "2026-11-28T20:43:05Z",
  written_by: "rules",
  written_by_words: "Written from the rules, because no model key is set on this deployment.",
  status: "ready",
  facts: [
    {
      text: "The rule integration_reconnect opened this alert. Its state is open.",
      evidence: [
        { ref: "alert:7.rule", value: "integration_reconnect" },
        { ref: "alert:7.state", value: "open" },
      ],
    },
    {
      text: "The integration is in the state needs_reconnect. Failed pulls in a row: 2.",
      evidence: [
        { ref: "integration:youtube.state", value: "needs_reconnect" },
        { ref: "integration:youtube.consecutive_failures", value: "2" },
      ],
    },
  ],
  facts_removed: 0,
  removed: [],
  unknowns: ["Why it happened. The rules read stored values and no logs."],
  likely_cause: "A vendor refused our credentials, and one refresh of the token did not help.",
  risk: "A vendor refused our credentials after one refresh. Pulls have stopped.",
  flags: [],
  steps: 0,
  action: "ask_owner_to_reconnect",
  action_words: "Ask the owner to reconnect",
  action_target: "integration:youtube",
  action_refused: null,
  action_state: "proposed",
  action_result: null,
  alert_state: "open",
  note_hash: "9f2c1a",
  decision: null,
  outcome: null,
  outcome_detail: null,
  outcome_at: null,
};

describe("the first note on an alert", () => {
  it("shows what is confirmed with the stored values behind it, and which path wrote it", async () => {
    serve({ "GET /api/alerts": [ALERT], "GET /api/triage": [NOTE] });
    renderApp("/alerts");
    const note = within(await screen.findByRole("article", { name: ALERT.title }));
    expect(note.getByText(/Written from the rules, because no model key is set/)).toBeVisible();
    expect(note.getByText("Every fact checked")).toBeVisible();
    const fact = note.getByText(/needs_reconnect\. Failed pulls in a row: 2/).closest("li") as HTMLElement;
    expect(fact).toHaveTextContent("integration:youtube.state = needs_reconnect");
    expect(fact).toHaveTextContent("integration:youtube.consecutive_failures = 2");
    expect(note.getByText(/Why it happened/)).toBeVisible();
    expect(note.getByText("This is a reading, not a checked fact.")).toBeVisible();
    expect(note.getByText("Ask the owner to reconnect")).toBeVisible();
    expect(note.getByText("integration:youtube")).toBeVisible();
    expect(screen.getByRole("link", { name: "Read the first note" })).toHaveAttribute(
      "href",
      "#note-7",
    );
  });

  it("sends an approval for the note as it was read", async () => {
    const approved: TriageNote = {
      ...NOTE,
      action_state: "approved",
      decision: { decision: "approved", by: "Dana Whitlock", at: "2026-11-28T20:50:00Z" },
    };
    const calls = serve({
      "GET /api/alerts": [ALERT],
      "GET /api/triage": [NOTE],
      "POST /api/triage/3/decision": approved,
    });
    renderApp("/alerts");
    await userEvent.click(
      await screen.findByRole("button", { name: "Approve: ask the owner to reconnect" }),
    );
    expect(await screen.findByText(/Approved: ask the owner to reconnect/)).toBeVisible();
    const sent = calls.find((call) => call.path === "/api/triage/3/decision");
    expect(sent?.body).toEqual({ decision: "approve", note_hash: "9f2c1a" });
  });

  it("offers no action for an alert that has resolved by itself", async () => {
    const late: TriageNote = { ...NOTE, alert_state: "resolved" };
    serve({ "GET /api/alerts": [ALERT], "GET /api/triage": [late] });
    renderApp("/alerts");
    const note = within(await screen.findByRole("article", { name: ALERT.title }));
    expect(
      note.getByText("The alert resolved before anyone answered. Nothing is left to approve."),
    ).toBeVisible();
    expect(note.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
    expect(note.queryByRole("button", { name: "Decline" })).not.toBeInTheDocument();
  });

  it("says when statements were taken out and when a line from a log was cut", async () => {
    const reviewed: TriageNote = {
      ...NOTE,
      written_by: "model",
      written_by_words: "Written by the model, checked by code.",
      status: "needs_review",
      facts: NOTE.facts.slice(0, 1),
      facts_removed: 2,
      removed: [
        "It quotes a value that is not the stored one. It cited: integration:youtube.state.",
        "It cites something that is not a reference. It cited: runbook_text.",
      ],
      flags: ["action_refused", "instruction_in_data"],
      action: "no_action",
      action_words: "No action",
      action_target: null,
      action_refused: "The action is not one of the six that may be proposed.",
      action_state: "none",
    };
    serve({ "GET /api/alerts": [ALERT], "GET /api/triage": [reviewed] });
    renderApp("/alerts");
    const note = within(await screen.findByRole("article", { name: ALERT.title }));
    expect(note.getByText("Needs review")).toBeVisible();
    expect(note.getByText(/2 statements were taken out/)).toBeVisible();
    const reasons = within(note.getByRole("list", { name: "Why statements were taken out" }));
    expect(reasons.getAllByRole("listitem")).toHaveLength(2);
    expect(reasons.getByText(/not a reference\. It cited: runbook_text\./)).toBeVisible();
    expect(note.getByText(/It was cut before the model saw it/)).toBeVisible();
    expect(note.getByText(/not one of the six that may be proposed/)).toBeVisible();
    expect(note.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
  });

  it("shows no way to answer to a person who may not approve", async () => {
    const reader = {
      ...me,
      role: "account_manager",
      permissions: me.permissions.filter((permission) => permission !== "approve_action"),
    };
    serve({ "GET /api/session": reader, "GET /api/alerts": [ALERT], "GET /api/triage": [NOTE] });
    renderApp("/alerts");
    const note = within(await screen.findByRole("article", { name: ALERT.title }));
    expect(note.getByText("An operations manager or an admin answers this.")).toBeVisible();
    expect(note.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
    expect(note.queryByRole("button", { name: "Decline" })).not.toBeInTheDocument();
  });

  it("shows what the action did and what the follow up found", async () => {
    const ended: TriageNote = {
      ...NOTE,
      action_state: "done",
      action_result: "The owner of the integration is asked to reconnect it.",
      decision: { decision: "approved", by: "Dana Whitlock", at: "2026-11-28T20:50:00Z" },
      outcome: "not_cleared",
      outcome_detail: "The alert is still open. The action did not clear it yet.",
      outcome_at: "2026-11-28T20:55:00Z",
    };
    serve({ "GET /api/alerts": [ALERT], "GET /api/triage": [ended] });
    renderApp("/alerts");
    const note = within(await screen.findByRole("article", { name: ALERT.title }));
    expect(note.getByText(/Approved by Dana Whitlock/)).toBeVisible();
    expect(note.getByText(/The owner of the integration is asked to reconnect it/)).toBeVisible();
    expect(note.getByText("The alert is still open. The action did not clear it yet.")).toBeVisible();
    expect(note.queryByRole("button", { name: /Approve/ })).not.toBeInTheDocument();
  });
});
