import { render, screen } from "@testing-library/react";
import { expect, test, vi } from "vitest";

import { App } from "./App";

test("the page says the data is a demo", async () => {
  vi.stubGlobal(
    "fetch",
    vi.fn(() => Promise.resolve(new Response("{}", { status: 200 }))),
  );
  render(<App />);
  expect(screen.getByText("Demo data. Fictional agency.")).toBeInTheDocument();
  expect(await screen.findByText("Service: ok")).toBeInTheDocument();
});
