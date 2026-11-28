import * as Popover from "@radix-ui/react-popover";
import { useEffect, useId, useRef, useState } from "react";

import type { Figure } from "../api/types";
import {
  agencyDay,
  addDays,
  formatAgo,
  formatCount,
  formatRange,
  formatTime,
  formatValue,
  label,
} from "../lib/format";
import { Lamp, LampGlyph, STATUS_LAMP } from "./Lamp";

const BASIS: Record<Figure["basis"], string> = {
  gross: "Gross, what fans paid",
  net: "Net, after the platform fee",
  count: "A count",
};

/** The contract of a figure. The service refuses to build one without all of these. */
const CONTRACT = [
  "value",
  "unit",
  "status",
  "reason",
  "source",
  "period_start",
  "period_end",
  "timezone",
  "basis",
  "pulled_at",
  "run_id",
  "cells",
  "excluded",
  "exclusions",
  "estimate",
  "restated",
] as const satisfies readonly (keyof Figure)[];

/** Which parts of the contract an answer lacks. Empty for anything the service sends. */
export function missingFields(figure: unknown): string[] {
  if (typeof figure !== "object" || figure === null) return [...CONTRACT];
  return CONTRACT.filter((field) => !(field in figure));
}

/** The period of a figure runs to the start of the day after its last day. */
function periodDays(figure: Figure): [string, string] {
  const first = agencyDay(figure.period_start);
  const last = addDays(agencyDay(figure.period_end), -1);
  return [first, last];
}

/** A number added up across platforms draws on several sources. Each one is named. */
function sourceText(source: string): string {
  if (source === "none") return "Nothing pulled yet";
  return source.split(", ").map(label).join(", ");
}

export function figureText(figure: Figure): string {
  return figure.value === null ? "no data" : formatValue(figure.value, figure.unit);
}

/** Everything a figure knows about itself. Shown wherever a number is opened. */
export function FigureFacts({ figure, now }: { figure: Figure; now: Date }) {
  const [first, last] = periodDays(figure);
  const kind = STATUS_LAMP[figure.status];
  const listId = useId();
  return (
    <div className="facts">
      <div className="facts__head">
        <span className="facts__value mono">{figureText(figure)}</span>
        <Lamp kind={kind} tag />
      </div>
      <p className="facts__reason">{figure.reason}</p>
      <dl className="facts__list">
        <dt>Source</dt>
        <dd>{sourceText(figure.source)}</dd>
        <dt>Period</dt>
        <dd>{formatRange(first, last)}</dd>
        <dt>Time zone</dt>
        <dd>{figure.timezone}</dd>
        <dt>Basis</dt>
        <dd>{BASIS[figure.basis]}</dd>
        <dt>Pulled</dt>
        <dd>
          {figure.pulled_at === null
            ? "Never"
            : `${formatTime(figure.pulled_at)} (${formatAgo(figure.pulled_at, now)})`}
        </dd>
        <dt>Run</dt>
        <dd className="mono">{figure.run_id === null ? "none" : figure.run_id}</dd>
        <dt>Cells</dt>
        <dd>
          {formatCount(figure.cells)} in the period,{" "}
          {figure.excluded === 0 ? "none left out" : `${formatCount(figure.excluded)} left out`}
        </dd>
      </dl>
      {figure.exclusions.length > 0 && (
        <div className="facts__block">
          {/* Not a heading: the panel opens on any page, under any heading level. */}
          <p className="facts__title" id={listId}>
            Left out of this number
          </p>
          <ul aria-labelledby={listId}>
            {figure.exclusions.map((exclusion) => (
              <li key={`${exclusion.status}:${exclusion.reason}`}>
                <LampGlyph
                  tone={STATUS_LAMP[exclusion.status].tone}
                  shape={STATUS_LAMP[exclusion.status].shape}
                />
                <span>
                  {formatCount(exclusion.cells)} {exclusion.cells === 1 ? "cell" : "cells"},{" "}
                  {STATUS_LAMP[exclusion.status].word.toLowerCase()}. {exclusion.reason}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
      {figure.estimate !== null && figure.excluded > 0 && (
        <p className="facts__note">
          With the cells that are left out it would be about{" "}
          <span className="mono">{formatValue(figure.estimate, figure.unit)}</span>. That part is
          not verified.
        </p>
      )}
      {figure.restated && (
        <p className="facts__note">
          Restated. A cell in this number changed after it had first been verified.
        </p>
      )}
    </div>
  );
}

interface FigureCellProps {
  figure: Figure;
  /** What the number is, for people who cannot see where it sits. */
  name: string;
  /** Totals say under the number how much they leave out. */
  showExcluded?: boolean;
  /** Also show what the number would be with the cells it leaves out, labeled as an estimate. */
  showEstimate?: boolean;
}

/**
 * A number on the board. It is never drawn alone: the lamp beside it says whether it is
 * verified, and opening it shows where it came from. A number that is not verified also
 * sits on its tint, so a full table can be scanned for exceptions.
 */
export function FigureCell(props: FigureCellProps) {
  // A number that arrives without its status or its source is not shown at all. The types
  // already forbid it. This is for an answer that does not match its own contract.
  const missing = missingFields(props.figure);
  if (missing.length > 0) {
    return (
      <span className="figure figure--refused" role="note">
        Not shown: this number came without its {missing.slice(0, 3).join(", ")}
        {missing.length > 3 ? " and more" : ""}.
      </span>
    );
  }
  return <CompleteFigure {...props} />;
}

function CompleteFigure({
  figure,
  name,
  showExcluded = false,
  showEstimate = false,
}: FigureCellProps) {
  const [open, setOpen] = useState(false);
  // Hover and keyboard focus show the panel for as long as they last. A click pins it.
  const pinned = useRef(false);
  const justClosed = useRef(false);
  const timer = useRef<number | undefined>(undefined);
  const kind = STATUS_LAMP[figure.status];
  const leftOut =
    showExcluded && figure.excluded > 0
      ? `leaves out ${formatCount(figure.excluded)} of ${formatCount(figure.cells)} cells`
      : null;
  const estimate =
    showEstimate && figure.excluded > 0 && figure.estimate !== null
      ? formatValue(figure.estimate, figure.unit)
      : null;
  // Everything drawn on the button is also in its name, in the same order, so that a person
  // who speaks to the screen can say what they read.
  const drawn = [figureText(figure), leftOut, estimate === null ? null : `estimate ${estimate}`]
    .filter((part) => part !== null)
    .join(", ");

  useEffect(() => () => window.clearTimeout(timer.current), []);

  const later = (next: boolean, delay: number) => {
    window.clearTimeout(timer.current);
    timer.current = window.setTimeout(() => {
      if (next || !pinned.current) setOpen(next);
    }, delay);
  };

  return (
    <Popover.Root
      open={open}
      onOpenChange={(next) => {
        window.clearTimeout(timer.current);
        if (!next) {
          pinned.current = false;
          justClosed.current = true; // focus comes back to the button; do not reopen on it
        }
        setOpen(next);
      }}
    >
      <Popover.Trigger asChild>
        <button
          type="button"
          className={`figure figure--${figure.status}`}
          aria-label={`${name}: ${drawn}, ${kind.word.toLowerCase()}. ${figure.reason}`}
          onPointerEnter={(event) => {
            if (event.pointerType === "mouse") later(true, 250);
          }}
          onPointerLeave={(event) => {
            if (event.pointerType === "mouse") later(false, 150);
          }}
          onFocus={(event) => {
            if (justClosed.current) return;
            if (focusIsVisible(event.currentTarget)) later(true, 0);
          }}
          onBlur={() => {
            justClosed.current = false;
            later(false, 0);
          }}
          onClick={(event) => {
            // Without this the click would close what the hover had just opened.
            event.preventDefault();
            window.clearTimeout(timer.current);
            pinned.current = true;
            setOpen(true);
          }}
        >
          <span className="figure__main">
            <span className="figure__value mono">{figureText(figure)}</span>
            <LampGlyph tone={kind.tone} shape={kind.shape} />
          </span>
          {/* The spaces are not drawn. They keep the words apart for anything that reads the
              button as text, such as a checker that compares it with the name. */}
          {leftOut !== null && (
            <>
              {" "}
              <span className="figure__excluded">{leftOut}</span>
            </>
          )}
          {estimate !== null && (
            <>
              {" "}
              <span className="figure__excluded">
                estimate <span className="mono">{estimate}</span>
              </span>
            </>
          )}
        </button>
      </Popover.Trigger>
      <Popover.Portal>
        <Popover.Content
          className="popover"
          aria-label={`${name}: where it comes from`}
          side="bottom"
          align="end"
          sideOffset={6}
          collisionPadding={12}
          onOpenAutoFocus={(event) => {
            if (!pinned.current) event.preventDefault();
          }}
          onPointerEnter={() => window.clearTimeout(timer.current)}
          onPointerLeave={(event) => {
            if (event.pointerType === "mouse") later(false, 150);
          }}
        >
          <FigureFacts figure={figure} now={new Date()} />
        </Popover.Content>
      </Popover.Portal>
    </Popover.Root>
  );
}

function focusIsVisible(element: Element): boolean {
  try {
    return element.matches(":focus-visible");
  } catch {
    return false; // an engine without the selector: the click path still works
  }
}
