import { useMeta } from "../app/session";
import { addDays } from "../lib/format";
import { useSetParams } from "../lib/params";

const PRESETS = [7, 28, 90];

interface PeriodPickerProps {
  /** The period the page is showing, as the service resolved it. */
  first: string;
  last: string;
}

/**
 * The period of a page. Presets first, because nobody wants a calendar for the last seven
 * days. Periods end yesterday at the latest: a roll up covers closed days only.
 */
export function PeriodPicker({ first, last }: PeriodPickerProps) {
  const meta = useMeta();
  const setParams = useSetParams();
  const yesterday = meta.data ? addDays(meta.data.today, -1) : last;
  const earliest = meta.data?.history_start ?? first;

  const preset = (days: number): { first: string; last: string } => {
    const start = addDays(yesterday, -(days - 1));
    return { first: start < earliest ? earliest : start, last: yesterday };
  };

  return (
    <div className="period" role="group" aria-label="Period">
      {PRESETS.map((days) => {
        const range = preset(days);
        const here = range.first === first && range.last === last;
        return (
          <button
            key={days}
            type="button"
            className={`tab${here ? " tab--here" : ""}`}
            aria-pressed={here}
            onClick={() => setParams(days === 7 ? { first: "", last: "" } : range)}
          >
            Last {days} days
          </button>
        );
      })}
      <label className="field field--inline">
        <span>From</span>
        <input
          type="date"
          value={first}
          min={earliest}
          max={last}
          onChange={(event) => {
            if (event.target.value) setParams({ first: event.target.value, last });
          }}
        />
      </label>
      <label className="field field--inline">
        <span>To</span>
        <input
          type="date"
          value={last}
          min={first}
          max={yesterday}
          onChange={(event) => {
            if (event.target.value) setParams({ first, last: event.target.value });
          }}
        />
      </label>
    </div>
  );
}
