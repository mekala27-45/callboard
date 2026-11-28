import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { me } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

const KINDS = {
  token_expiry: ["instagram", "links", "subscriptions", "tiktok", "youtube"],
  late_statement: ["subscriptions"],
  downtime: ["instagram", "links", "subscriptions", "tiktok", "youtube"],
};
const NONE = { faults: [], kinds: KINDS, max_minutes: 10 };
const ACTIVE = {
  id: 3,
  integration: "youtube",
  kind: "token_expiry",
  strength: 2,
  starts_at: new Date(Date.now() - 30_000).toISOString(),
  ends_at: new Date(Date.now() + 90_000).toISOString(),
  active: true,
  created_by: "person:1",
};

describe("the chaos page", () => {
  it("starts one fault with its strength and its minutes and shows when it clears", async () => {
    let started = false;
    const calls = serve({
      "GET /upstream/admin/faults": () => (started ? { ...NONE, faults: [ACTIVE] } : NONE),
      "POST /upstream/admin/faults": () => {
        started = true;
        return ACTIVE;
      },
      "GET /api/alerts": [],
    });
    renderApp("/chaos");
    await screen.findByRole("heading", { name: "One fault" });
    await userEvent.selectOptions(screen.getByLabelText("Integration"), "youtube");
    await userEvent.selectOptions(screen.getByLabelText("Fault"), "token_expiry");
    await userEvent.click(screen.getByRole("button", { name: "Start the fault" }));

    expect(calls.find((call) => call.method === "POST")?.body).toEqual({
      integration: "youtube",
      kind: "token_expiry",
      strength: 2,
      minutes: 2,
    });
    const active = (await screen.findByRole("heading", { name: "Active faults" }))
      .closest("section") as HTMLElement;
    const row = (await within(active).findByRole("rowheader", { name: "YouTube" }))
      .closest("tr") as HTMLElement;
    expect(row).toHaveTextContent("Token expiry");
    expect(row).toHaveTextContent(/in \d+ (s|min)/);
    expect(within(row).getByRole("button", { name: "Clear now" })).toBeInTheDocument();
  });

  it("offers only the faults that apply to the chosen integration", async () => {
    serve({ "GET /upstream/admin/faults": NONE, "GET /api/alerts": [] });
    renderApp("/chaos");
    await screen.findByRole("heading", { name: "One fault" });
    const fault = screen.getByLabelText("Fault");
    await userEvent.selectOptions(screen.getByLabelText("Integration"), "tiktok");
    expect(within(fault).queryByRole("option", { name: "Late statement" })).not.toBeInTheDocument();
    await userEvent.selectOptions(screen.getByLabelText("Integration"), "subscriptions");
    expect(within(fault).getByRole("option", { name: "Late statement" })).toBeInTheDocument();
  });

  it("runs the full drill: five faults, then a pull, a resend and a tick so nothing waits", async () => {
    const calls = serve({
      "GET /upstream/admin/faults": NONE,
      "POST /upstream/admin/faults": ACTIVE,
      "POST /upstream/admin/resend": { queued: 5 },
      "POST /upstream/admin/tick": { sent: 5 },
      "POST /api/systems/schedules/posts.youtube/run": { ok: true, message: "Queued." },
      "POST /api/systems/schedules/posts.tiktok/run": { ok: true, message: "Queued." },
      "POST /api/systems/schedules/posts.instagram/run": { ok: true, message: "Queued." },
      "GET /api/alerts": [],
    });
    renderApp("/chaos");
    await userEvent.click(await screen.findByRole("button", { name: "Run the full drill" }));
    expect(await screen.findByText(/The drill is running: five faults/)).toBeInTheDocument();

    const posts = calls.filter((call) => call.method === "POST");
    const faults = posts.filter((call) => call.path === "/upstream/admin/faults");
    expect(faults.map((call) => (call.body as { integration: string }).integration)).toEqual([
      "youtube",
      "tiktok",
      "instagram",
      "subscriptions",
      "links",
    ]);
    expect(faults.every((call) => (call.body as { minutes: number }).minutes <= 3)).toBe(true);
    expect(posts.map((call) => call.path).slice(5)).toEqual([
      "/api/systems/schedules/posts.youtube/run",
      "/api/systems/schedules/posts.tiktok/run",
      "/api/systems/schedules/posts.instagram/run",
      "/upstream/admin/resend",
      "/upstream/admin/tick",
    ]);
  });

  it("does not exist for anyone but an admin", async () => {
    serve({
      "GET /api/alerts": [],
      "GET /api/session": { ...me, role: "ops_manager", permissions: ["view_today", "ack_alert"] },
    });
    renderApp("/chaos");
    expect(await screen.findByRole("heading", { name: "Nothing here" })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Chaos" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run the full drill" })).not.toBeInTheDocument();
  });

  it("says that the switches are off on a deployment without demo mode", async () => {
    // No route answers for the switches there, also for an admin.
    serve({ "GET /api/alerts": [] });
    renderApp("/chaos");
    expect(await screen.findByText(/The fault switches are off here\./)).toBeInTheDocument();
  });
});
