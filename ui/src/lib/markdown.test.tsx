import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { Markdown, parseMarkdown } from "./markdown";

const RUNBOOK = `# The outside monitor failed

## Check first

1. The repository issue labeled incident.
2. Run the same check yourself. It needs nothing but Python:

   \`\`\`
   python scripts/smoke.py --base-url https://the-live-address
   \`\`\`

3. Read the failing line:
   - \`health\`: the web process does not answer.
   - \`ready\`: the scheduler or the queue is behind.

## Fix

- The host is down: restart the service.
- A bad deploy: revert the last merge
  on main.
`;

describe("the runbook reader", () => {
  it("keeps code and bullets inside the numbered step they belong to", () => {
    const blocks = parseMarkdown(RUNBOOK);
    expect(blocks.map((block) => block.kind)).toEqual([
      "heading",
      "heading",
      "list",
      "heading",
      "list",
    ]);
    const steps = blocks[2];
    if (steps?.kind !== "list") throw new Error("expected the numbered list");
    expect(steps.ordered).toBe(true);
    expect(steps.items.map((item) => item.map((block) => block.kind))).toEqual([
      ["paragraph"],
      ["paragraph", "code"],
      ["paragraph", "list"],
    ]);
    const fix = blocks[4];
    if (fix?.kind !== "list") throw new Error("expected the bullet list");
    expect(fix.ordered).toBe(false);
    expect(fix.items[1]).toEqual([
      { kind: "paragraph", text: "A bad deploy: revert the last merge on main." },
    ]);
  });

  it("draws the page without its title and marks code as code", () => {
    render(<Markdown source={RUNBOOK} skipTitle />);
    expect(screen.queryByText("The outside monitor failed")).not.toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Check first" })).toBeInTheDocument();
    const steps = screen.getAllByRole("list")[0] as HTMLElement;
    expect(within(steps).getByText(/python scripts\/smoke\.py/).tagName).toBe("CODE");
    expect(within(steps).getByText("health").tagName).toBe("CODE");
  });

  it("treats text from a file as text, never as markup", () => {
    render(<Markdown source={"A line with <script>alert(1)</script> and <b>bold</b>."} />);
    expect(screen.getByText(/<script>alert\(1\)<\/script>/)).toBeInTheDocument();
    expect(document.querySelector("script")).toBeNull();
    expect(document.querySelector("b")).toBeNull();
  });
});
