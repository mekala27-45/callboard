import { useEffect, useRef, useState } from "react";
import type { ReactNode } from "react";

interface TableWrapProps {
  /** What the table holds. Read out when the frame becomes a stop for the keyboard. */
  label: string;
  /** Keep the table to a fixed height and scroll inside it. */
  capped?: boolean;
  /** Dim the table while newer rows are on their way. */
  waiting?: boolean;
  children: ReactNode;
}

/**
 * The frame around a table. A table wider or taller than its frame scrolls inside it, and a
 * box that scrolls has to be reachable without a mouse. Only then does the frame become a
 * named stop for the keyboard, so a page of tables that fit adds no stops. It is a group and
 * not a region: the section around it is already the landmark with that name.
 */
export function TableWrap({ label, capped = false, waiting = false, children }: TableWrapProps) {
  const frame = useRef<HTMLDivElement>(null);
  const [scrolls, setScrolls] = useState(false);

  useEffect(() => {
    const box = frame.current;
    if (box === null || typeof ResizeObserver === "undefined") return;
    const measure = () =>
      setScrolls(box.scrollWidth > box.clientWidth || box.scrollHeight > box.clientHeight);
    const observer = new ResizeObserver(measure);
    observer.observe(box);
    for (const child of box.children) observer.observe(child);
    measure();
    return () => observer.disconnect();
  }, []);

  const names = ["tablewrap"];
  if (capped) names.push("tablewrap--capped");
  if (waiting) names.push("tablewrap--waiting");
  return (
    <div
      ref={frame}
      className={names.join(" ")}
      role={scrolls ? "group" : undefined}
      aria-label={scrolls ? label : undefined}
      tabIndex={scrolls ? 0 : undefined}
    >
      {children}
    </div>
  );
}
