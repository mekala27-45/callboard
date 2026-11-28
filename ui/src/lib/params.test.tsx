import { screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { renderWith } from "../test/render";
import { useParam, useSetParams } from "./params";

function Filters() {
  const [show, setShow] = useParam("show", "due");
  const [platform, setPlatform] = useParam("platform");
  const setParams = useSetParams();
  return (
    <>
      <output data-testid="values">
        {show} {platform}
      </output>
      <button
        type="button"
        onClick={() => {
          // Two changes before the router has applied the first.
          setShow("missed");
          setPlatform("tiktok");
        }}
      >
        Both at once
      </button>
      <button type="button" onClick={() => setShow("due")}>
        Back to the default
      </button>
      <button type="button" onClick={() => setParams({ first: "2026-11-01", platform: "" })}>
        Several in one step
      </button>
    </>
  );
}

describe("filters in the address", () => {
  it("keep the first change when a second follows before the address has moved", async () => {
    renderWith(<Filters />, "/?operator=7");
    await userEvent.click(screen.getByRole("button", { name: "Both at once" }));
    expect(screen.getByTestId("address")).toHaveTextContent(
      "/?operator=7&show=missed&platform=tiktok",
    );
    expect(screen.getByTestId("values")).toHaveTextContent("missed tiktok");
  });

  it("leave a value out of the address when it is the default", async () => {
    renderWith(<Filters />, "/?show=missed&platform=x");
    await userEvent.click(screen.getByRole("button", { name: "Back to the default" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/?platform=x");
  });

  it("set several in one step and drop the empty ones", async () => {
    renderWith(<Filters />, "/?show=missed&platform=x");
    await userEvent.click(screen.getByRole("button", { name: "Several in one step" }));
    expect(screen.getByTestId("address")).toHaveTextContent("/?show=missed&first=2026-11-01");
  });
});
