import type { CadenceState, Status } from "../api/types";

/**
 * A lamp is how the console shows a state: a shape, a color and a word. The shape differs
 * for every state, so nothing depends on telling two colors apart.
 */
export type Tone = "verified" | "unverified" | "mismatch" | "stale" | "info";
export type Shape = "disc" | "ring" | "diamond" | "half";

export interface LampKind {
  tone: Tone;
  shape: Shape;
  word: string;
}

export const STATUS_LAMP: Record<Status, LampKind> = {
  verified: { tone: "verified", shape: "disc", word: "Verified" },
  unverified: { tone: "unverified", shape: "ring", word: "Unverified" },
  mismatch: { tone: "mismatch", shape: "diamond", word: "Mismatch" },
  stale: { tone: "stale", shape: "half", word: "Stale" },
};

export const CADENCE_LAMP: Record<CadenceState, LampKind> = {
  done: { tone: "verified", shape: "disc", word: "Done" },
  due: { tone: "info", shape: "ring", word: "Due" },
  missed: { tone: "mismatch", shape: "diamond", word: "Missed" },
  cannot_confirm: { tone: "stale", shape: "half", word: "Cannot confirm" },
};

const FALLBACK: LampKind = { tone: "stale", shape: "half", word: "Unknown" };

/** States of integrations, jobs, alerts and breaks, mapped onto the same four lamps. */
const STATE_LAMP: Record<string, LampKind> = {
  ok: { tone: "verified", shape: "disc", word: "OK" },
  recovered: { tone: "verified", shape: "disc", word: "Recovered" },
  resolved: { tone: "verified", shape: "disc", word: "Resolved" },
  closed: { tone: "verified", shape: "disc", word: "Closed" },
  degraded: { tone: "unverified", shape: "ring", word: "Degraded" },
  throttled: { tone: "unverified", shape: "ring", word: "Asked to wait" },
  deferred: { tone: "unverified", shape: "ring", word: "Deferred" },
  acknowledged: { tone: "unverified", shape: "ring", word: "Acknowledged" },
  repair_requested: { tone: "unverified", shape: "ring", word: "Repair requested" },
  needs_reconnect: { tone: "mismatch", shape: "diamond", word: "Needs reconnect" },
  failed: { tone: "mismatch", shape: "diamond", word: "Failed" },
  dead: { tone: "mismatch", shape: "diamond", word: "Dead" },
  open: { tone: "mismatch", shape: "diamond", word: "Open" },
  paused: { tone: "stale", shape: "half", word: "Paused" },
  running: { tone: "info", shape: "ring", word: "Running" },
  queued: { tone: "info", shape: "ring", word: "Queued" },
};

export function stateLamp(state: string): LampKind {
  return STATE_LAMP[state] ?? { ...FALLBACK, word: state.replaceAll("_", " ") };
}

export function LampGlyph({ tone, shape }: Pick<LampKind, "tone" | "shape">) {
  return (
    <svg className={`lamp__glyph lamp__glyph--${tone}`} viewBox="0 0 12 12" aria-hidden="true">
      {shape === "disc" && <circle cx="6" cy="6" r="5" fill="currentColor" />}
      {shape === "ring" && (
        <circle cx="6" cy="6" r="4" fill="none" stroke="currentColor" strokeWidth="2" />
      )}
      {shape === "diamond" && <path d="M6 0.5 11.5 6 6 11.5 0.5 6Z" fill="currentColor" />}
      {shape === "half" && (
        <>
          <circle cx="6" cy="6" r="4.25" fill="none" stroke="currentColor" strokeWidth="1.5" />
          <path d="M6 1.75a4.25 4.25 0 0 0 0 8.5Z" fill="currentColor" />
        </>
      )}
    </svg>
  );
}

interface LampProps {
  kind: LampKind;
  /** Override the word, for example "Missed yesterday". */
  word?: string;
  /** In a dense numeric cell the word is read out but not drawn. */
  wordHidden?: boolean;
  /** Draw the lamp as a tag on its tint. */
  tag?: boolean;
}

export function Lamp({ kind, word, wordHidden = false, tag = false }: LampProps) {
  const text = word ?? kind.word;
  return (
    <span className={`lamp${tag ? ` lamp--tag lamp--tag-${kind.tone}` : ""}`}>
      <LampGlyph tone={kind.tone} shape={kind.shape} />
      <span className={wordHidden ? "sr-only" : "lamp__word"}>{text}</span>
    </span>
  );
}
