import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { accounts, clone, incident, incidents, operator } from "../test/fixtures";
import { refuse, renderApp, serve } from "../test/render";

const base = { "GET /api/alerts": [], "GET /api/accounts": accounts };

describe("the account health page", () => {
  it("lists active incidents with their owner and next follow up", async () => {
    serve({ ...base, "GET /api/health-incidents": incidents });
    renderApp("/health");
    expect(await screen.findByRole("heading", { name: "Account health" })).toBeVisible();
    const row = screen.getByRole("row", { name: /Ban on maraellison_demo/ });
    expect(row).toHaveTextContent("Open");
    expect(row).toHaveTextContent("Marcus Bell");
    expect(row).toHaveTextContent("29 November");
    expect(within(row).getByRole("link", { name: /Ban on/ })).toHaveAttribute("href", "/health/1");
    expect(screen.getByRole("button", { name: /^Active/ })).toHaveTextContent("1");
  });

  it("marks a follow up that is overdue and says by how much", async () => {
    const late = clone(incidents);
    const first = late.rows[0];
    if (first) {
      first.follow_up_due = "2026-11-25";
      first.overdue = true;
    }
    late.counts.overdue = 1;
    const calls = serve({ ...base, "GET /api/health-incidents": late });
    renderApp("/health");
    expect(await screen.findByText("3 days overdue")).toBeVisible();
    await userEvent.click(screen.getByRole("button", { name: /Follow up overdue/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/health?show=overdue");
    expect(calls.some((call) => call.path.includes("show=overdue"))).toBe(true);
  });

  it("says what an empty list means", async () => {
    const none = { ...incidents, rows: [], counts: { active: 0, overdue: 0, ended: 0 } };
    serve({ ...base, "GET /api/health-incidents": none });
    renderApp("/health");
    expect(await screen.findByText("No account has trouble right now.")).toBeVisible();
  });

  it("reports an incident under one key, so a second press opens no second incident", async () => {
    let attempts = 0;
    const calls = serve({
      ...base,
      "GET /api/health-incidents": incidents,
      "GET /api/health-incidents/1": incident,
      "POST /api/health-incidents": () => {
        attempts += 1;
        return attempts === 1
          ? new Response(
              JSON.stringify({
                code: "invalid_input",
                message: "Some fields need another look.",
                fields: { summary: "Say what happened, in a sentence." },
              }),
              { status: 422, headers: { "Content-Type": "application/json" } },
            )
          : incident;
      },
    });
    renderApp("/health");
    await userEvent.click(await screen.findByRole("button", { name: "Report an incident" }));
    const dialog = within(await screen.findByRole("dialog", { name: "Report an incident" }));
    const account = accounts.rows[0];
    await userEvent.selectOptions(dialog.getByLabelText("Account"), String(account?.account_id));
    await userEvent.selectOptions(dialog.getByLabelText("Kind"), "ban");
    await userEvent.type(dialog.getByLabelText("What happened"), "banned");
    await userEvent.click(dialog.getByRole("button", { name: "Report the incident" }));
    expect(dialog.getByLabelText("What happened")).toHaveAccessibleDescription(
      "Say what happened, in a sentence.",
    );

    await userEvent.type(dialog.getByLabelText("What happened"), " after three reports on a reel");
    await userEvent.click(dialog.getByRole("button", { name: "Report the incident" }));
    expect(await screen.findByRole("heading", { name: "Ban on maraellison_demo" })).toBeVisible();
    expect(screen.getByTestId("address")).toHaveTextContent("/health/1");

    const sent = calls.filter((c) => c.method === "POST" && c.path === "/api/health-incidents");
    expect(sent).toHaveLength(2);
    expect(sent[0]?.headers["Idempotency-Key"]).toMatch(/^[0-9a-f-]{36}$/);
    expect(sent[1]?.headers["Idempotency-Key"]).toBe(sent[0]?.headers["Idempotency-Key"]);
    expect(sent[1]?.body).toMatchObject({ kind: "ban", follow_up_due: "2026-11-29" });
  });
});

describe("one incident", () => {
  it("shows what happened, who owns it and the timeline", async () => {
    serve({ ...base, "GET /api/health-incidents/1": incident });
    renderApp("/health/1");
    expect(await screen.findByRole("heading", { name: "Ban on maraellison_demo" })).toBeVisible();
    const facts = within(screen.getByRole("region", { name: "The incident" }));
    expect(facts.getByText("Owner").nextElementSibling).toHaveTextContent("Marcus Bell");
    expect(facts.getByText("Case number").nextElementSibling).toHaveTextContent("None yet");
    const timeline = within(screen.getByRole("region", { name: "Timeline" }));
    expect(timeline.getByRole("listitem")).toHaveTextContent("Reported by Dana Whitlock");
  });

  it("asks for what the new state needs and shows what the service answered", async () => {
    const moved = clone(incident);
    moved.state = "appeal_sent";
    moved.platform_reference = "CASE-4411";
    moved.timeline.push({
      at: "2026-11-28T22:40:00Z",
      actor: "Dana Whitlock",
      kind: "moved",
      from_state: "open",
      to_state: "appeal_sent",
      body: "Sent the appeal through the support form.",
    });
    const calls = serve({
      ...base,
      "GET /api/health-incidents/1": incident,
      "POST /api/health-incidents/1/move": moved,
    });
    renderApp("/health/1");
    const form = within(await screen.findByRole("region", { name: "Move the incident" }));
    // Appeal sent is the first choice. It needs a case number and a date.
    expect(form.getByLabelText("Case number from the platform")).toBeVisible();
    expect(form.getByLabelText("Next follow up")).toBeVisible();
    await userEvent.selectOptions(form.getByLabelText("New state"), "recovered");
    expect(form.queryByLabelText("Next follow up")).not.toBeInTheDocument();
    expect(form.queryByLabelText("Case number from the platform")).not.toBeInTheDocument();

    await userEvent.selectOptions(form.getByLabelText("New state"), "appeal_sent");
    await userEvent.type(form.getByLabelText("What happened"), "Sent the appeal through the form.");
    await userEvent.type(form.getByLabelText("Case number from the platform"), "CASE-4411");
    await userEvent.click(form.getByRole("button", { name: "Move it" }));

    expect(await screen.findByText("The incident is now appeal sent.")).toBeVisible();
    expect(screen.getByText("Moved from open to appeal sent by Dana Whitlock")).toBeVisible();
    const sent = calls.find((call) => call.path === "/api/health-incidents/1/move");
    expect(sent?.body).toEqual({
      to: "appeal_sent",
      note: "Sent the appeal through the form.",
      platform_reference: "CASE-4411",
      follow_up_due: "2026-11-30",
    });
  });

  it("lets a reporter add a note and offers them no move", async () => {
    const mine = { ...clone(incident), moves: [] };
    serve({ ...base, "GET /api/session": operator, "GET /api/health-incidents/1": mine });
    renderApp("/health/1");
    expect(await screen.findByRole("heading", { name: "Add a note" })).toBeVisible();
    expect(screen.queryByRole("heading", { name: "Move the incident" })).not.toBeInTheDocument();
  });

  it("shows an incident outside your accounts as a page that does not exist", async () => {
    serve({
      ...base,
      "GET /api/health-incidents/77": refuse(404, "not_found", "Nothing here."),
    });
    renderApp("/health/77");
    expect(await screen.findByRole("heading", { name: "Nothing here" })).toBeVisible();
  });
});
