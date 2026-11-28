import type { ReactNode } from "react";

/**
 * Just enough Markdown for the runbooks: headings, paragraphs, bullet and numbered lists
 * that can nest, fenced code and inline code. Everything becomes React elements, so text
 * from a file is never treated as markup.
 */
export type Block =
  | { kind: "heading"; level: number; text: string }
  | { kind: "paragraph"; text: string }
  | { kind: "code"; text: string }
  | { kind: "list"; ordered: boolean; items: Block[][] };

const ITEM = /^(- |\d+\. )(.*)$/;
const STARTS_BLOCK = /^(#{1,3} |```|- |\d+\. )/;

export function parseMarkdown(source: string): Block[] {
  return parseLines(source.split("\n"));
}

function parseLines(lines: string[]): Block[] {
  const blocks: Block[] = [];
  let at = 0;
  const line = (index: number) => lines[index] ?? "";

  while (at < lines.length) {
    const current = line(at);
    if (current.trim() === "") {
      at += 1;
      continue;
    }
    const heading = /^(#{1,3}) (.+)$/.exec(current);
    if (heading) {
      blocks.push({ kind: "heading", level: (heading[1] ?? "").length, text: heading[2] ?? "" });
      at += 1;
      continue;
    }
    if (current.startsWith("```")) {
      const body: string[] = [];
      at += 1;
      while (at < lines.length && !line(at).startsWith("```")) {
        body.push(line(at));
        at += 1;
      }
      at += 1;
      blocks.push({ kind: "code", text: body.join("\n") });
      continue;
    }
    const first = ITEM.exec(current);
    if (first) {
      const ordered = first[1] !== "- ";
      const items: Block[][] = [];
      while (at < lines.length) {
        // A blank line between two items does not end the list.
        let next = at;
        while (next < lines.length && line(next).trim() === "") next += 1;
        const start = ITEM.exec(line(next));
        if (!start || (start[1] !== "- ") !== ordered) break;
        at = next;
        const indent = " ".repeat((start[1] ?? "").length);
        const own = [start[2] ?? ""];
        at += 1;
        // Lines indented under the marker belong to the item, across blank lines too.
        while (at < lines.length) {
          const below = line(at);
          if (below.startsWith(indent) && below.trim() !== "") {
            own.push(below.slice(indent.length));
          } else if (below.trim() === "" && line(at + 1).startsWith(indent)) {
            own.push("");
          } else {
            break;
          }
          at += 1;
        }
        items.push(parseLines(own));
      }
      blocks.push({ kind: "list", ordered, items });
      continue;
    }
    const text = [current.trim()];
    at += 1;
    while (at < lines.length && line(at).trim() !== "" && !STARTS_BLOCK.test(line(at))) {
      text.push(line(at).trim());
      at += 1;
    }
    blocks.push({ kind: "paragraph", text: text.join(" ") });
  }
  return blocks;
}

function inline(text: string): ReactNode[] {
  return text
    .split("`")
    .map((part, index) => (index % 2 === 1 ? <code key={index}>{part}</code> : part));
}

function renderBlock(block: Block, key: number): ReactNode {
  if (block.kind === "heading") {
    return block.level <= 2 ? (
      <h2 key={key}>{inline(block.text)}</h2>
    ) : (
      <h3 key={key}>{inline(block.text)}</h3>
    );
  }
  if (block.kind === "paragraph") return <p key={key}>{inline(block.text)}</p>;
  if (block.kind === "code") {
    return (
      <pre key={key}>
        <code>{block.text}</code>
      </pre>
    );
  }
  const items = block.items.map((item, index) => (
    <li key={index}>
      {item.map((child, childIndex) =>
        // A lone paragraph in an item is just the item's text.
        child.kind === "paragraph" && item.length === 1
          ? inline(child.text)
          : renderBlock(child, childIndex),
      )}
    </li>
  ));
  return block.ordered ? <ol key={key}>{items}</ol> : <ul key={key}>{items}</ul>;
}

interface MarkdownProps {
  source: string;
  /** The page shows the first heading as its own title. */
  skipTitle?: boolean;
}

export function Markdown({ source, skipTitle = false }: MarkdownProps) {
  const blocks = parseMarkdown(source);
  const shown =
    skipTitle && blocks[0]?.kind === "heading" && blocks[0].level === 1 ? blocks.slice(1) : blocks;
  return <div className="prose">{shown.map(renderBlock)}</div>;
}
