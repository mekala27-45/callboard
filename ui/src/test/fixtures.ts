import type {
  AbsenceOut,
  AccountsPage,
  CreatorDetail,
  Figure,
  IncidentDetail,
  IncidentsPage,
  Me,
  Meta,
  Portfolio,
  Reliability,
  Scorecards,
  SheetState,
  Systems,
  Today,
} from "../api/types";
import absencesJson from "./fixtures/absences.json";
import accountsJson from "./fixtures/accounts.json";
import creatorJson from "./fixtures/creator.json";
import incidentJson from "./fixtures/incident.json";
import incidentsJson from "./fixtures/incidents.json";
import meJson from "./fixtures/me.json";
import metaJson from "./fixtures/meta.json";
import portfolioJson from "./fixtures/portfolio.json";
import reliabilityJson from "./fixtures/reliability.json";
import scorecardJson from "./fixtures/scorecard.json";
import sheetJson from "./fixtures/sheet.json";
import systemsJson from "./fixtures/systems.json";
import todayJson from "./fixtures/today.json";

// Cut from real answers of the service running the seeded demo agency. Every name and
// handle in them is made up.
export const me = meJson as Me;
export const meta = metaJson as Meta;
export const today = todayJson as unknown as Today;
export const portfolio = portfolioJson as unknown as Portfolio;
export const creator = creatorJson as unknown as CreatorDetail;
export const systems = systemsJson as unknown as Systems;
export const accounts = accountsJson as unknown as AccountsPage;
export const absences = absencesJson as unknown as AbsenceOut[];
export const incidents = incidentsJson as unknown as IncidentsPage;
export const incident = incidentJson as unknown as IncidentDetail;
export const scorecard = scorecardJson as unknown as Scorecards;
export const sheet = sheetJson as unknown as SheetState;
export const reliability = reliabilityJson as unknown as Reliability;

/** The permissions of each seeded role, for tests about what a role is offered. */
export const operator: Me = {
  ...me,
  name: "Josie Park",
  role: "operator",
  permissions: ["report_health", "view_accounts", "view_creator", "view_health", "view_today"],
};

export function clone<T>(value: T): T {
  return structuredClone(value);
}

export function figure(changes: Partial<Figure> = {}): Figure {
  return {
    value: 3473451,
    unit: "usd_cents",
    status: "verified",
    reason: "Every cell is verified.",
    source: "subscription statement",
    period_start: "2026-11-21T05:00:00Z",
    period_end: "2026-11-28T05:00:00Z",
    timezone: "America/New_York",
    basis: "net",
    pulled_at: "2026-11-28T19:46:07Z",
    run_id: 315,
    cells: 1078,
    excluded: 0,
    exclusions: [],
    estimate: null,
    restated: false,
    ...changes,
  };
}
