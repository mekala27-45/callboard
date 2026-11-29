import { describe, expect, it } from "vitest";

import { stateLamp } from "./Lamp";

describe("the lamp of a state", () => {
  it("has a word of its own for work that is going on", () => {
    expect(stateLamp("running")).toMatchObject({ word: "Running", shape: "ring" });
    expect(stateLamp("failed")).toMatchObject({ word: "Failed", shape: "diamond" });
  });
});
