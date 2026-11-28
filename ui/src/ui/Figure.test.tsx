import { screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { figure } from "../test/fixtures";
import { renderWith } from "../test/render";
import { FigureCell } from "./Figure";
import { STATUS_LAMP } from "./Lamp";

describe("a figure on the board", () => {
  it("shows its value and, when opened, everything about where it came from", async () => {
    renderWith(<FigureCell figure={figure()} name="Net revenue, total" />);
    const number = screen.getByRole("button", { name: /Net revenue, total: \$34,734\.51, verified/ });
    await userEvent.click(number);

    const panel = within(await screen.findByRole("dialog"));
    expect(panel.getByText("Every cell is verified.")).toBeInTheDocument();
    const facts: Record<string, string> = {
      Source: "Subscription statement",
      Period: "21 to 27 November 2026",
      "Time zone": "America/New_York",
      Basis: "Net, after the platform fee",
      Run: "315",
      Cells: "1,078 in the period, none left out",
    };
    for (const [term, value] of Object.entries(facts)) {
      const definition = panel.getByText(term).nextElementSibling;
      expect(definition).toHaveTextContent(value);
    }
    expect(panel.getByText("Pulled").nextElementSibling).toHaveTextContent(/28 Nov, 2:46 PM/);
  });

  it("says beside a total how much it leaves out, and lists why when opened", async () => {
    const partial = figure({
      value: 2000000,
      status: "unverified",
      reason: "Leaves out 21 of 63 cells. The statement for 27 November is late.",
      cells: 63,
      excluded: 21,
      exclusions: [
        { status: "unverified", cells: 21, reason: "The statement for 27 November is late." },
      ],
      estimate: 3473451,
    });
    renderWith(<FigureCell figure={partial} name="Net revenue, total" showExcluded />);
    expect(screen.getByText("leaves out 21 of 63 cells")).toBeVisible();

    await userEvent.click(screen.getByRole("button"));
    const panel = within(await screen.findByRole("dialog"));
    expect(panel.getByText("Left out of this number")).toBeInTheDocument();
    expect(panel.getByText(/21 cells, unverified\. The statement for 27 November is late\./))
      .toBeInTheDocument();
    expect(panel.getByText(/it would be about/)).toHaveTextContent(
      "With the cells that are left out it would be about $34,734.51. That part is not verified.",
    );
  });

  it("names a status in words for anyone who cannot tell the colors apart", () => {
    const stale = figure({ status: "stale", reason: "The last pull is 30 hours old." });
    renderWith(<FigureCell figure={stale} name="Followers, Mara Ellison" />);
    expect(
      screen.getByRole("button", {
        name: "Followers, Mara Ellison: $34,734.51, stale. The last pull is 30 hours old.",
      }),
    ).toHaveClass("figure--stale");
  });

  it("has everything drawn on it in its name, in the order it is drawn", async () => {
    const partial = figure({
      value: 2000000,
      status: "unverified",
      reason: "The statement for 27 November is late.",
      cells: 1063,
      excluded: 1021,
      estimate: 3473451,
    });
    renderWith(<FigureCell figure={partial} name="Net revenue" showExcluded showEstimate />);
    const number = screen.getByRole("button", {
      name: "Net revenue: $20,000.00, leaves out 1,021 of 1,063 cells, estimate $34,734.51, unverified. The statement for 27 November is late.",
    });
    expect(number).toHaveTextContent(
      "$20,000.00 leaves out 1,021 of 1,063 cells estimate $34,734.51",
    );

    await userEvent.click(number);
    expect(
      await screen.findByRole("dialog", { name: "Net revenue: where it comes from" }),
    ).toBeInTheDocument();
  });

  it("names every source of a number that is added up across platforms", async () => {
    const followers = figure({ source: "instagram, tiktok, x, youtube", unit: "count", basis: "count" });
    renderWith(<FigureCell figure={followers} name="Followers, total" />);
    await userEvent.click(screen.getByRole("button"));
    const panel = within(await screen.findByRole("dialog"));
    expect(panel.getByText("Source").nextElementSibling).toHaveTextContent(
      "Instagram, TikTok, X, YouTube",
    );
  });

  it("says no data where nothing is known, and never a zero", () => {
    const nothing = figure({ value: null, status: "unverified", reason: "Nothing pulled yet." });
    renderWith(<FigureCell figure={nothing} name="Views" />);
    expect(screen.getByRole("button")).toHaveTextContent("no data");
  });

  it("does not compile and does not render without its whole contract", () => {
    const partial: Record<string, unknown> = { ...figure() };
    delete partial.source;
    delete partial.status;
    // @ts-expect-error a figure without its source and status is not a Figure
    renderWith(<FigureCell figure={partial} name="Net revenue" />);
    const refusal = screen.getByRole("note");
    expect(refusal).toHaveTextContent("Not shown: this number came without its status, source.");
    expect(screen.queryByText("$34,734.51")).not.toBeInTheDocument();
    expect(screen.queryByRole("button")).not.toBeInTheDocument();
  });

  it("shows an estimate only when asked, and labels it as one", () => {
    const partial = figure({ value: 2000000, status: "unverified", cells: 63, excluded: 21, estimate: 3473451 });
    const { unmount } = renderWith(<FigureCell figure={partial} name="Net revenue" showExcluded />);
    expect(screen.queryByText(/estimate/)).not.toBeInTheDocument();
    unmount();
    renderWith(<FigureCell figure={partial} name="Net revenue" showExcluded showEstimate />);
    expect(screen.getByText(/estimate/)).toHaveTextContent("estimate $34,734.51");
    expect(screen.getByRole("button")).toHaveTextContent("$20,000.00");
  });

  it("marks a restated number as restated", async () => {
    renderWith(<FigureCell figure={figure({ restated: true })} name="Gross revenue" />);
    await userEvent.click(screen.getByRole("button"));
    expect(await screen.findByText(/Restated\. A cell in this number changed/)).toBeInTheDocument();
  });
});

describe("the lamps", () => {
  it("give every status its own shape and its own word", () => {
    const kinds = Object.values(STATUS_LAMP);
    expect(new Set(kinds.map((kind) => kind.shape)).size).toBe(kinds.length);
    expect(kinds.map((kind) => kind.word)).toEqual(["Verified", "Unverified", "Mismatch", "Stale"]);
  });
});
