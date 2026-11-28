import type { IncidentBrief } from "../api/types";
import { formatDay, label } from "../lib/format";
import type { LampKind } from "./Lamp";

export const KINDS = ["warning", "restriction", "ban", "access_failure", "security"];

/** An incident that is being worked is not yet good or bad. Only its end is. */
const STATE: Record<string, LampKind> = {
  open: { tone: "mismatch", shape: "diamond", word: "Open" },
  appeal_sent: { tone: "unverified", shape: "ring", word: "Appeal sent" },
  waiting_on_platform: { tone: "unverified", shape: "ring", word: "Waiting on the platform" },
  waiting_on_creator: { tone: "unverified", shape: "ring", word: "Waiting on the creator" },
  recovered: { tone: "verified", shape: "disc", word: "Recovered" },
  replaced: { tone: "stale", shape: "half", word: "Replaced" },
  closed: { tone: "stale", shape: "half", word: "Closed" },
};

export function incidentLamp(state: string): LampKind {
  return STATE[state] ?? { tone: "stale", shape: "half", word: label(state) };
}

/** How late a follow up is, in words. */
export function overdueBy(due: string, today: string): string {
  const days = Math.round((Date.parse(today) - Date.parse(due)) / 86_400_000);
  return days === 1 ? "1 day overdue" : `${days} days overdue`;
}

export function FollowUp({ incident, today }: { incident: IncidentBrief; today: string }) {
  if (incident.follow_up_due === null || incident.ended_at !== null) {
    return <span className="muted">None</span>;
  }
  return (
    <>
      {formatDay(incident.follow_up_due)}
      {incident.overdue && (
        <span className="cell__sub cell__sub--mismatch">
          {overdueBy(incident.follow_up_due, today)}
        </span>
      )}
    </>
  );
}
