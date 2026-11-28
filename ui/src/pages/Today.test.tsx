import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { clone, me, today } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

describe("the board for today", () => {
  it("lists what is due with its plan, its state and the reason", async () => {
    serve({ "GET /api/today": today });
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Today" })).toBeInTheDocument();
    expect(screen.getByText(/Saturday 28 November\. Posting data through/)).toBeInTheDocument();

    const list = screen.getByRole("table", { name: /Due today, by account and format/ });
    const rows = within(list).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(4);
    const first = today.due[0];
    expect(first).toBeDefined();
    expect(within(rows[0] as HTMLElement).getByRole("rowheader")).toHaveTextContent(
      first?.handle ?? "",
    );
    expect(rows[0]).toHaveTextContent(`${first?.published} of ${first?.planned}`);
    expect(rows[0]).toHaveTextContent("Due");
    expect(rows[0]).toHaveTextContent(first?.reason ?? "");
  });

  it("keeps the chosen list and filters in the address", async () => {
    serve({ "GET /api/today": today });
    renderApp("/");
    await userEvent.click(await screen.findByRole("button", { name: /Missed yesterday/ }));
    expect(screen.getByTestId("address")).toHaveTextContent("/?show=missed");
    expect(screen.getByRole("table", { name: /Missed yesterday/ })).toBeInTheDocument();

    await userEvent.selectOptions(screen.getByLabelText("Platform"), "snapchat");
    expect(screen.getByTestId("address")).toHaveTextContent("show=missed&platform=snapchat");
  });

  it("opens straight to a filtered list from an address someone shared", async () => {
    serve({ "GET /api/today": today });
    const person = today.by_operator[0];
    renderApp(`/?operator=${person?.person_id}`);
    await screen.findByRole("heading", { name: "Today" });
    const expected = today.due.filter((item) => item.owner === person?.name).length;
    expect(screen.getByText(`${expected} ${expected === 1 ? "row" : "rows"}`)).toBeInTheDocument();
  });

  it("puts posts with stale data under cannot confirm and never under missed", async () => {
    const stale = clone(today);
    stale.cannot_confirm = stale.due.map((item) => ({
      ...item,
      state: "cannot_confirm",
      reason: "The posting data is too old to tell.",
    }));
    stale.due = [];
    stale.missed = [];
    stale.counts = { done: 0, due: 0, missed: 0, cannot_confirm: stale.cannot_confirm.length };
    serve({ "GET /api/today": stale });
    renderApp("/?show=cannot_confirm");

    expect(await screen.findByText(/data too old to judge/)).toHaveTextContent(
      "4 planned posts have data too old to judge. They are listed under Cannot confirm, never under Missed.",
    );
    expect(screen.getByRole("button", { name: /Missed yesterday/ })).toHaveTextContent("0");
    const list = screen.getByRole("table", { name: /Cannot confirm/ });
    expect(within(list).getAllByText("Cannot confirm")).toHaveLength(4);
    expect(within(list).queryByText("Missed")).not.toBeInTheDocument();
  });

  it("shows an operator their own list, without the manager overview", async () => {
    const mine = clone(today);
    mine.by_operator = mine.by_operator.slice(0, 1);
    serve({
      "GET /api/today": mine,
      "GET /api/session": { ...me, role: "operator", permissions: ["view_today", "view_creator"] },
    });
    renderApp("/");
    await screen.findByRole("heading", { name: "Today" });
    expect(screen.queryByRole("heading", { name: "By operator" })).not.toBeInTheDocument();
    expect(screen.queryByRole("heading", { name: "Coverage gaps" })).not.toBeInTheDocument();
    // An operator is sent no alerts, so the page must not say that none is open.
    expect(screen.queryByRole("heading", { name: "Open alerts" })).not.toBeInTheDocument();
    expect(screen.queryByLabelText("Operator")).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Systems" })).not.toBeInTheDocument();
  });

  it("says what to do when a list is empty", async () => {
    const quiet = clone(today);
    quiet.missed = [];
    serve({ "GET /api/today": quiet });
    renderApp("/?show=missed");
    expect(await screen.findByText("Nothing was missed yesterday.")).toBeInTheDocument();
  });
});
