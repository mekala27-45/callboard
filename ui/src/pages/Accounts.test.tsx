import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { absences, accounts, me, operator } from "../test/fixtures";
import { refuse, renderApp, serve } from "../test/render";

const page = { "GET /api/accounts": accounts, "GET /api/absences": absences, "GET /api/alerts": [] };

function rowOf(handle: string, nth = 0): HTMLElement {
  const header = screen.getAllByRole("rowheader", { name: new RegExp(handle) })[nth];
  return header?.closest("tr") as HTMLElement;
}

describe("the accounts and coverage page", () => {
  it("says how many accounts have nobody in and why, row by row", async () => {
    serve(page);
    renderApp("/accounts");
    expect(await screen.findByRole("heading", { name: "Accounts and coverage" })).toBeVisible();
    expect(screen.getByText(/2 accounts have nobody to post on 28 November\./)).toBeVisible();
    expect(screen.getByText("5 accounts, 2 without a backup")).toBeVisible();

    const alone = rowOf("linusachterberg_demo");
    expect(alone).toHaveTextContent("Nobody in");
    expect(alone).toHaveTextContent("The primary operator is out and there is no backup.");
    expect(alone).toHaveTextContent("No backup");
    const backed = rowOf("maraellison_demo");
    expect(backed).toHaveTextContent("Covered");
    expect(backed).toHaveTextContent("The primary operator is out. The backup covers.");

    const out = screen.getByRole("region", { name: "Who is out" });
    expect(within(out).getByRole("row", { name: /Josie Park/ })).toHaveTextContent("Out sick");
  });

  it("keeps a filter in the address and asks the service with it", async () => {
    const calls = serve(page);
    renderApp("/accounts");
    await userEvent.selectOptions(await screen.findByLabelText("Cover"), "uncovered");
    expect(screen.getByTestId("address")).toHaveTextContent("/accounts?cover=uncovered");
    expect(calls.some((call) => call.path.includes("cover=uncovered"))).toBe(true);
    await userEvent.click(screen.getByRole("checkbox", { name: "Select linusachterberg_demo" }));
    expect(screen.getByText("1 selected")).toBeVisible();
    // A selection belongs to the list it was made in.
    await userEvent.selectOptions(screen.getByLabelText("Platform"), "tiktok");
    expect(screen.getByText("Select accounts to reassign them together.")).toBeVisible();
  });

  it("reassigns the selected accounts and shows a refusal under the field it is about", async () => {
    let attempts = 0;
    const calls = serve({
      ...page,
      "POST /api/accounts/reassign": () => {
        attempts += 1;
        if (attempts === 1) {
          return new Response(
            JSON.stringify({
              code: "invalid_input",
              message: "Some fields need another look.",
              fields: { backup_id: "Lily Tran is out today. Choose someone who is in." },
            }),
            { status: 422, headers: { "Content-Type": "application/json" } },
          );
        }
        return { ok: true, message: "Reassigned 2 accounts.", changed: 2, uncovered_today: 0 };
      },
    });
    renderApp("/accounts");
    await userEvent.click(
      await screen.findByRole("checkbox", { name: "Select linusachterberg_demo" }),
    );
    await userEvent.click(screen.getByRole("checkbox", { name: "Select juniper.gaming_demo" }));
    await userEvent.click(screen.getByRole("button", { name: "Reassign" }));

    const dialog = within(await screen.findByRole("dialog", { name: "Reassign 2 accounts" }));
    const lily = accounts.operators.find((person) => person.name === "Lily Tran");
    await userEvent.selectOptions(dialog.getByLabelText("Backup operator"), String(lily?.id));
    await userEvent.type(dialog.getByLabelText("Handoff note"), "Posts go out at nine and at five.");
    await userEvent.click(dialog.getByRole("button", { name: "Reassign 2 accounts" }));

    const backup = dialog.getByLabelText("Backup operator");
    expect(backup).toHaveAccessibleDescription("Lily Tran is out today. Choose someone who is in.");
    expect(backup).toBeInvalid();

    await userEvent.click(dialog.getByRole("button", { name: "Reassign 2 accounts" }));
    expect(await screen.findByText("Reassigned 2 accounts.")).toBeVisible();
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    const sent = calls.filter((call) => call.path === "/api/accounts/reassign");
    expect(sent[1]?.body).toEqual({
      account_ids: [
        accounts.rows.find((row) => row.handle === "linusachterberg_demo")?.account_id,
        accounts.rows.find((row) => row.handle === "juniper.gaming_demo")?.account_id,
      ],
      primary_id: null,
      backup_id: lily?.id,
      clear_backup: false,
      handoff_note: "Posts go out at nine and at five.",
    });
  });

  it("marks an operator out and says how many accounts that leaves with nobody", async () => {
    const calls = serve({
      ...page,
      "POST /api/absences": { ...absences[0], id: 9, person: "Ben Okoro", uncovered_accounts: 1 },
    });
    renderApp("/accounts");
    const form = within(await screen.findByRole("form", { name: "Mark an operator out" }));
    const ben = accounts.operators.find((person) => person.name === "Ben Okoro");
    await userEvent.selectOptions(form.getByLabelText("Operator"), String(ben?.id));
    await userEvent.click(form.getByRole("button", { name: "Mark out" }));
    expect(
      await screen.findByText(
        "Ben Okoro is marked out. 1 account has nobody in on at least one of those days.",
      ),
    ).toBeVisible();
    const sent = calls.find((call) => call.method === "POST" && call.path === "/api/absences");
    expect(sent?.body).toMatchObject({
      person_id: ben?.id,
      first_day: "2026-11-28",
      last_day: "2026-11-28",
    });
  });

  it("says in the form when a person is already marked out for those days", async () => {
    serve({
      ...page,
      "POST /api/absences": refuse(
        409,
        "conflict",
        "Josie Park is already marked out from 28 November to 28 November. Remove that absence first.",
      ),
    });
    renderApp("/accounts");
    const form = within(await screen.findByRole("form", { name: "Mark an operator out" }));
    await userEvent.selectOptions(form.getByLabelText("Operator"), "6");
    await userEvent.click(form.getByRole("button", { name: "Mark out" }));
    expect(await form.findByRole("alert")).toHaveTextContent("is already marked out");
  });

  it("offers an operator no way to change who owns an account", async () => {
    serve({ ...page, "GET /api/session": operator });
    renderApp("/accounts");
    await screen.findByRole("heading", { name: "Accounts and coverage" });
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.queryByRole("form", { name: "Mark an operator out" })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Remove/ })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reassign" })).not.toBeInTheDocument();
    expect(me.permissions).toContain("manage_ownership"); // the admin of the other tests has it
  });
});
