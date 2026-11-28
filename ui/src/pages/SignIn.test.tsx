import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { me, portfolio, today } from "../test/fixtures";
import { refuse, renderApp, serve } from "../test/render";

const PEOPLE = [
  { id: 1, name: "Avery Lindholm", role: "admin" },
  { id: 2, name: "Dana Whitlock", role: "ops_manager" },
  { id: 11, name: "Grace Keller", role: "finance" },
];
const OPTIONS = { agency: "Kestrel Lane Creators", notice: "Demo data. Fictional agency.", demo_mode: true };
const SIGNED_OUT = () => refuse(401, "unauthorized", "Sign in to continue.");

describe("signing in", () => {
  it("sends a person without a session to the sign in page and back afterwards", async () => {
    let signedIn = false;
    const calls = serve({
      "GET /api/session": () => (signedIn ? me : SIGNED_OUT()),
      "GET /api/session/options": OPTIONS,
      "GET /api/session/demo": PEOPLE,
      "POST /api/session/demo": () => {
        signedIn = true;
        return me;
      },
      "GET /api/portfolio": portfolio,
    });
    renderApp("/portfolio?platform=x");
    expect(await screen.findByRole("heading", { name: "Sign in as a demo person" })).toBeVisible();
    expect(screen.getByTestId("address")).toHaveTextContent(
      "/sign-in?next=%2Fportfolio%3Fplatform%3Dx",
    );
    expect(screen.getAllByText("Demo data. Fictional agency.")[0]).toBeVisible();

    await userEvent.click(await screen.findByRole("button", { name: "Sign in as Dana Whitlock" }));
    expect(await screen.findByRole("heading", { name: "Portfolio" })).toBeVisible();
    expect(screen.getByTestId("address")).toHaveTextContent("/portfolio?platform=x");
    expect(calls.find((call) => call.method === "POST")?.body).toEqual({ person_id: 2 });
  });

  it("does not follow a next address that points outside the console", async () => {
    let signedIn = false;
    serve({
      "GET /api/session": () => (signedIn ? me : SIGNED_OUT()),
      "GET /api/session/options": OPTIONS,
      "GET /api/session/demo": PEOPLE,
      "POST /api/session/demo": () => {
        signedIn = true;
        return me;
      },
      "GET /api/today": today,
    });
    renderApp("/sign-in?next=//elsewhere.example/steal");
    await userEvent.click(await screen.findByRole("button", { name: "Sign in as Avery Lindholm" }));
    expect(await screen.findByRole("heading", { name: "Today" })).toBeVisible();
    expect(screen.getByTestId("address")).toHaveTextContent(/^\/$/);
  });

  it("shows what the service said when a password is refused", async () => {
    serve({
      "GET /api/session": SIGNED_OUT,
      "GET /api/session/options": { ...OPTIONS, demo_mode: false },
      "POST /api/session": () =>
        refuse(401, "unauthorized", "That address and password do not match."),
    });
    renderApp("/sign-in");
    await userEvent.type(await screen.findByLabelText("Email"), "someone@kestrellane.example");
    await userEvent.type(screen.getByLabelText("Password"), "not it");
    await userEvent.click(screen.getByRole("button", { name: "Sign in" }));
    expect(await screen.findByRole("alert")).toHaveTextContent(
      "That address and password do not match.",
    );
    expect(screen.queryByText("Sign in as a demo person")).not.toBeInTheDocument();
  });

  it("starts a role with no board for today on the portfolio", async () => {
    serve({
      "GET /api/session": {
        ...me,
        name: "Grace Keller",
        role: "finance",
        permissions: ["view_portfolio", "view_creator", "view_revenue"],
      },
      "GET /api/portfolio": portfolio,
    });
    renderApp("/");
    expect(await screen.findByRole("heading", { name: "Portfolio" })).toBeVisible();
    expect(screen.queryByRole("link", { name: "Today" })).not.toBeInTheDocument();
  });
});
