import type { Figure } from "../api/types";

/** Days follow the agency clock. Every date and time on screen is shown in this zone. */
export const AGENCY_TZ = "America/New_York";
export const AGENCY_PLACE = "New York time";

const counts = new Intl.NumberFormat("en-US");
const compact = new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: 1 });
const dollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  minimumFractionDigits: 2,
});
const wholeDollars = new Intl.NumberFormat("en-US", {
  style: "currency",
  currency: "USD",
  maximumFractionDigits: 0,
});

export function formatCount(value: number): string {
  return counts.format(value);
}

/** Money arrives as integer cents and is only turned into dollars here, for display. */
export function formatMoney(cents: number): string {
  return dollars.format(cents / 100);
}

export function formatValue(value: number, unit: Figure["unit"]): string {
  return unit === "usd_cents" ? formatMoney(value) : formatCount(value);
}

/**
 * Short form for axis ticks: 12K, $1.2K. Never used for a figure a person acts on. An axis
 * that covers a narrow range asks for more digits, so two ticks never read the same.
 */
export function formatCompact(value: number, unit: Figure["unit"], digits = 1): string {
  const short = digits === 1 ? compact : compactWith(digits);
  if (unit === "usd_cents") {
    const whole = value / 100;
    return Math.abs(whole) >= 10000 ? `$${short.format(whole)}` : wholeDollars.format(whole);
  }
  return Math.abs(value) >= 10000 ? short.format(value) : counts.format(value);
}

function compactWith(digits: number): Intl.NumberFormat {
  return new Intl.NumberFormat("en-US", { notation: "compact", maximumFractionDigits: digits });
}

/** How many digits axis ticks need so that the lowest and the highest value differ. */
export function tickDigits(low: number, high: number): number {
  if (high <= 0 || high === low) return 1;
  const spread = (high - low) / high;
  if (spread < 0.005) return 3;
  return spread < 0.05 ? 2 : 1;
}

/** A share in percent. A very small share keeps two digits and is never shown as zero. */
export function formatPercent(part: number, whole: number): string {
  if (whole === 0) return "no data";
  const percent = (part / whole) * 100;
  if (percent === 0) return "0%";
  if (percent >= 10) return `${percent.toFixed(0)}%`;
  if (percent >= 1) return `${percent.toFixed(1)}%`;
  if (percent >= 0.1) return `${percent.toFixed(2)}%`;
  return `${Number(percent.toPrecision(2))}%`;
}

// A plain date such as 2026-11-27 names a day on the agency calendar. It is parsed and
// printed as UTC so the browser's own zone can never move it to the day before.
function plainDate(day: string): Date {
  return new Date(`${day}T00:00:00Z`);
}

const dayLong = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "long", timeZone: "UTC" });
const dayShort = new Intl.DateTimeFormat("en-GB", { day: "numeric", month: "short", timeZone: "UTC" });
const dayFull = new Intl.DateTimeFormat("en-GB", {
  weekday: "long",
  day: "numeric",
  month: "long",
  timeZone: "UTC",
});
const dayWithYear = new Intl.DateTimeFormat("en-GB", {
  day: "numeric",
  month: "long",
  year: "numeric",
  timeZone: "UTC",
});

export function formatDay(day: string): string {
  return dayLong.format(plainDate(day));
}

export function formatDayShort(day: string): string {
  return dayShort.format(plainDate(day));
}

export function formatDayFull(day: string): string {
  return dayFull.format(plainDate(day));
}

export function formatDayWithYear(day: string): string {
  return dayWithYear.format(plainDate(day));
}

export function formatRange(first: string, last: string): string {
  if (first === last) return formatDayWithYear(first);
  const sameMonth = first.slice(0, 7) === last.slice(0, 7);
  const start = sameMonth ? String(plainDate(first).getUTCDate()) : formatDay(first);
  return `${start} to ${formatDayWithYear(last)}`;
}

/** The calendar day in the agency zone that an instant falls on, as YYYY-MM-DD. */
export function agencyDay(instant: string | Date): string {
  const parts = new Intl.DateTimeFormat("en-CA", {
    timeZone: AGENCY_TZ,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(typeof instant === "string" ? new Date(instant) : instant);
  return parts;
}

export function addDays(day: string, count: number): string {
  const date = plainDate(day);
  date.setUTCDate(date.getUTCDate() + count);
  return date.toISOString().slice(0, 10);
}

const clock = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: AGENCY_TZ,
});

/** A time on the agency clock. The date is added when it is not the day being looked at. */
export function formatTime(instant: string, today?: string): string {
  const time = clock.format(new Date(instant));
  const day = agencyDay(instant);
  return today !== undefined && day === today ? time : `${formatDayShort(day)}, ${time}`;
}

export function formatAgo(instant: string, now: Date): string {
  const seconds = Math.max(0, Math.round((now.getTime() - new Date(instant).getTime()) / 1000));
  if (seconds < 60) return "just now";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min ago`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `${hours} h ago`;
  return `${Math.round(hours / 24)} days ago`;
}

export function formatUntil(instant: string, now: Date): string {
  const seconds = Math.round((new Date(instant).getTime() - now.getTime()) / 1000);
  if (seconds <= 0) return "now";
  if (seconds < 60) return `in ${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `in ${minutes} min`;
  const hours = Math.round(minutes / 60);
  if (hours < 48) return `in ${hours} h`;
  return `in ${Math.round(hours / 24)} days`;
}

export function formatDuration(seconds: number): string {
  if (seconds < 60) return `${seconds} s`;
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  const hours = Math.floor(minutes / 60);
  return `${hours} h ${minutes % 60} min`;
}

/** instagram to Instagram, x to X, new_subscription to New subscription. */
export function label(term: string): string {
  if (term === "x") return "X";
  if (term === "tiktok") return "TikTok";
  if (term === "youtube") return "YouTube";
  const words = term.replaceAll("_", " ").replaceAll("-", " ");
  return words.charAt(0).toUpperCase() + words.slice(1);
}

const hourOfDay = new Intl.DateTimeFormat("en-US", {
  hour: "numeric",
  minute: "2-digit",
  timeZone: "UTC",
});

/** The schedules this system uses, said in words. Anything else is shown as it is written. */
export function cronWords(cron: string): string {
  const [minute, hour, day, month, weekday] = cron.trim().split(/\s+/);
  if (minute === undefined || hour === undefined) return cron;
  if (day !== "*" || month !== "*" || weekday !== "*") return cron;
  if (hour === "*") {
    if (minute === "*") return "Every minute";
    const step = /^(?:\*|\d+-59)\/(\d+)$/.exec(minute);
    if (step) return `Every ${step[1]} minutes`;
    return /^\d+$/.test(minute) ? `Every hour at minute ${minute}` : cron;
  }
  if (/^\d+$/.test(minute) && /^\d+$/.test(hour)) {
    const at = new Date(Date.UTC(2000, 0, 1, Number(hour), Number(minute)));
    return `Every day at ${hourOfDay.format(at)}`;
  }
  return cron;
}
