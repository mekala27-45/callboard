import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { me } from "../test/fixtures";
import { renderApp, serve } from "../test/render";

const operator = { ...me, role: "operator", permissions: ["view_today", "view_creator"] };

describe("pages and roles", () => {
  it.each(["/portfolio", "/systems", "/alerts", "/runbooks/data-stale", "/chaos"])(
    "shows %s to an operator as a page that does not exist, and asks the service nothing",
    async (address) => {
      const calls = serve({ "GET /api/session": operator });
      renderApp(address);
      expect(await screen.findByRole("heading", { name: "Nothing here" })).toBeInTheDocument();
      const asked = calls.map((call) => call.path.split("?")[0]);
      expect(asked.filter((path) => path !== "/api/session" && path !== "/api/meta")).toEqual([]);
    },
  );
});
