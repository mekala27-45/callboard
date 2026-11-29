import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import type { DrillOut } from "../api/types";
import { me } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

const DRILL: DrillOut = {
  key: "vendor_refuses_token",
  name: "A vendor refuses our token",
  teaches: "What a broken integration looks like on every page, and how to bring it back.",
  steps: ["Start the fault. YouTube now refuses our token and our credentials."],
  expect: ["Systems: YouTube says Needs reconnect, and the row says what to do."],
  recover: ["Systems page: press Reconnect on YouTube."],
  runbook: "integration-reconnect",
  fault: { integration: "youtube", kind: "token_expiry", strength: 2, minutes: 5 },
  resend: 0,
  times_completed: 1,
  completions: [
    {
      id: 4,
      by: "Marcus Bell",
      at: "2026-11-28T20:50:00Z",
      minutes: 9,
      passed: true,
      note: "The alert cleared a minute after the reconnect.",
    },
  ],
};

describe("the drills page", () => {
  it("shows what to do, what to look for, how to recover, and who has done it", async () => {
    serve({ "GET /api/drills": [DRILL] });
    renderApp("/drills");
    const drill = within(await screen.findByRole("article", { name: DRILL.name }));
    expect(drill.getByText(/YouTube now refuses our token/)).toBeVisible();
    expect(drill.getByText(/YouTube says Needs reconnect/)).toBeVisible();
    expect(drill.getByText(/press Reconnect on YouTube/)).toBeVisible();
    expect(drill.getByRole("link", { name: "Open the runbook" })).toHaveAttribute(
      "href",
      "/runbooks/integration-reconnect",
    );
    expect(drill.getByText(/Marcus Bell/)).toHaveTextContent("9 minutes");
    expect(drill.getByText("The alert cleared a minute after the reconnect.")).toBeVisible();
  });

  it("starts the fault of the drill for an admin", async () => {
    const calls = serve({
      "GET /api/drills": [DRILL],
      "POST /upstream/admin/faults": { id: 1 },
    });
    renderApp("/drills");
    await userEvent.click(await screen.findByRole("button", { name: "Start the fault" }));
    expect(await screen.findByText(/Started token expiry on YouTube for 5 minutes/)).toBeVisible();
    const sent = calls.find((call) => call.path === "/upstream/admin/faults");
    expect(sent?.body).toEqual(DRILL.fault);
  });

  it("shows what the service says is wrong with a record, under the field it belongs to", async () => {
    serve({
      "GET /api/drills": [DRILL],
      "POST /api/drills/vendor_refuses_token/completions": () =>
        new Response(
          JSON.stringify({
            code: "invalid_input",
            message: "Some fields need another look.",
            fields: {
              minutes: "Give the minutes it took, from 1 to 1440.",
              note: "Say in a sentence what you saw. That is the record.",
            },
            request_id: "test-request",
          }),
          { status: 422, headers: { "Content-Type": "application/json" } },
        ),
    });
    renderApp("/drills");
    const form = within(await screen.findByRole("form", { name: `Record: ${DRILL.name}` }));
    await userEvent.click(form.getByRole("button", { name: "Record the drill" }));
    expect(await form.findByText("Give the minutes it took, from 1 to 1440.")).toBeVisible();
    expect(form.getByLabelText("What you saw")).toHaveAccessibleDescription(
      "Say in a sentence what you saw. That is the record.",
    );
  });

  it("sends a record and says so", async () => {
    const calls = serve({
      "GET /api/drills": [DRILL],
      "POST /api/drills/vendor_refuses_token/completions": { id: 5 },
    });
    renderApp("/drills");
    const form = within(await screen.findByRole("form", { name: `Record: ${DRILL.name}` }));
    await userEvent.type(form.getByLabelText("Minutes it took"), "7");
    await userEvent.type(form.getByLabelText("What you saw"), "The lamp turned within a minute.");
    await userEvent.click(form.getByRole("button", { name: "Record the drill" }));
    expect(await screen.findByText(`Recorded: ${DRILL.name}.`)).toBeVisible();
    const sent = calls.find((call) => call.path.endsWith("/completions"));
    expect(sent?.body).toEqual({ minutes: 7, note: "The lamp turned within a minute." });
  });

  it("lets an account manager record a drill and leaves the fault to an admin", async () => {
    const manager = {
      ...me,
      role: "account_manager",
      permissions: me.permissions.filter((permission) => permission !== "use_chaos"),
    };
    serve({ "GET /api/session": manager, "GET /api/drills": [DRILL] });
    renderApp("/drills");
    const drill = within(await screen.findByRole("article", { name: DRILL.name }));
    expect(drill.queryByRole("button", { name: "Start the fault" })).not.toBeInTheDocument();
    expect(drill.getByText(/An admin starts the fault/)).toBeVisible();
    expect(drill.getByRole("button", { name: "Record the drill" })).toBeVisible();
  });
});
