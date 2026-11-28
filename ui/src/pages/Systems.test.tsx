import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clone, me, systems } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

describe("the systems page", () => {
  it("shows each integration with its state, its next action and its owner", async () => {
    const broken = clone(systems);
    const youtube = broken.integrations[0];
    if (!youtube) throw new Error("the fixture has no integration");
    youtube.kind = "youtube";
    youtube.state = "needs_reconnect";
    youtube.next_action = "Reconnect it. The vendor refused the stored credentials.";
    youtube.last_error = "The vendor refused a fresh token.";
    serve({ "GET /api/systems": broken, "GET /api/systems/audit": [] });
    renderApp("/systems");

    const row = (await screen.findByRole("rowheader", { name: "YouTube" })).closest("tr");
    expect(row).not.toBeNull();
    const cells = within(row as HTMLElement);
    expect(cells.getByText("Needs reconnect")).toBeInTheDocument();
    expect(cells.getByText("The vendor refused a fresh token.")).toBeInTheDocument();
    expect(cells.getByText(/^Reconnect it\./)).toBeInTheDocument();
    expect(cells.getByText(youtube.owner)).toBeInTheDocument();
    expect(cells.getByText(`Backup ${youtube.backup}`)).toBeInTheDocument();
  });

  it("runs a schedule now and says what the service answered", async () => {
    const calls = serve({
      "GET /api/systems": systems,
      "GET /api/systems/audit": [],
      "POST /api/systems/schedules/posts.youtube/run": {
        ok: true,
        message: "Queued posts.youtube. It runs within a few seconds.",
      },
    });
    renderApp("/systems");
    const row = (await screen.findByText("posts.youtube")).closest("tr");
    await userEvent.click(within(row as HTMLElement).getByRole("button", { name: "Run now" }));
    expect(
      await screen.findByText("Queued posts.youtube. It runs within a few seconds."),
    ).toBeInTheDocument();
    expect(calls.filter((call) => call.method === "POST").map((call) => call.path)).toEqual([
      "/api/systems/schedules/posts.youtube/run",
    ]);
    // The page asks again, so the new run shows up without a reload.
    expect(calls.filter((call) => call.path === "/api/systems")).toHaveLength(2);
  });

  it("says a schedule in words and keeps the expression beside it", async () => {
    serve({ "GET /api/systems": systems, "GET /api/systems/audit": [] });
    renderApp("/systems");
    const row = (await screen.findByText("metrics.instagram")).closest("tr") as HTMLElement;
    expect(within(row).getByText("Every day at 6:15 AM")).toBeInTheDocument();
    expect(within(row).getByText("15 6 * * *")).toBeInTheDocument();
    expect(within(row).getByText("Has not run yet")).toBeInTheDocument();
  });

  it("offers no button that the role would be refused", async () => {
    const calls = serve({
      "GET /api/systems": systems,
      "GET /api/session": { ...me, role: "account_manager", permissions: ["view_systems"] },
    });
    renderApp("/systems");
    await screen.findByRole("heading", { name: "Integrations" });
    expect(screen.queryByRole("button", { name: "Reconnect" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run now" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Audit log" })).not.toBeInTheDocument();
    expect(calls.some((call) => call.path === "/api/systems/audit")).toBe(false);
  });

  it("shows a refusal from the service as it was said, with the request id", async () => {
    serve({
      "GET /api/systems": () =>
        new Response(
          JSON.stringify({
            code: "forbidden",
            message: "Your role does not allow this.",
            request_id: "abc123",
          }),
          { status: 403, headers: { "Content-Type": "application/json" } },
        ),
    });
    renderApp("/systems");
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Could not load the systems page. Your role does not allow this.");
    expect(alert).toHaveTextContent("Request id abc123");
  });
});
