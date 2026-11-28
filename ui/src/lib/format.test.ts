import { describe, expect, it } from "vitest";

import {
  addDays,
  agencyDay,
  cronWords,
  formatAgo,
  formatCompact,
  formatDay,
  formatMoney,
  formatPercent,
  formatRange,
  formatTime,
  label,
  tickDigits,
} from "./format";

describe("money and counts", () => {
  it("turns integer cents into dollars only for display", () => {
    expect(formatMoney(3473451)).toBe("$34,734.51");
    expect(formatMoney(-500)).toBe("-$5.00");
    expect(formatMoney(0)).toBe("$0.00");
  });

  it("shortens axis ticks and leaves small values whole", () => {
    expect(formatCompact(1250000, "count")).toBe("1.3M");
    expect(formatCompact(9500, "count")).toBe("9,500");
    expect(formatCompact(1250000, "usd_cents")).toBe("$12.5K");
    expect(formatCompact(95000, "usd_cents")).toBe("$950");
  });

  it("says no data when there is nothing to divide by", () => {
    expect(formatPercent(1, 0)).toBe("no data");
    expect(formatPercent(21, 1000)).toBe("2.1%");
    expect(formatPercent(250, 1000)).toBe("25%");
  });

  it("never rounds a small share down to zero", () => {
    expect(formatPercent(397, 23655651)).toBe("0.0017%");
    expect(formatPercent(5, 1000)).toBe("0.50%");
    expect(formatPercent(0, 1000)).toBe("0%");
  });

  it("gives a narrow axis enough digits to tell its ticks apart", () => {
    expect(tickDigits(8200000, 8400000)).toBe(2);
    expect(formatCompact(8250000, "count", 2)).toBe("8.25M");
    expect(formatCompact(8300000, "count", 2)).toBe("8.3M");
    expect(tickDigits(0, 4500000)).toBe(1);
    expect(tickDigits(1000000, 1001000)).toBe(3);
  });
});

describe("days on the agency calendar", () => {
  it("prints a plain date as that date, whatever zone the browser is in", () => {
    expect(formatDay("2026-11-27")).toBe("27 November");
    expect(formatRange("2026-11-21", "2026-11-27")).toBe("21 to 27 November 2026");
    expect(formatRange("2026-10-29", "2026-11-27")).toBe("29 October to 27 November 2026");
    expect(formatRange("2026-11-27", "2026-11-27")).toBe("27 November 2026");
  });

  it("puts an instant on the New York day it belongs to", () => {
    expect(agencyDay("2026-11-28T03:30:00Z")).toBe("2026-11-27"); // 10:30 PM the evening before
    expect(agencyDay("2026-11-28T05:00:00Z")).toBe("2026-11-28"); // midnight in New York
    expect(formatTime("2026-11-28T20:06:03Z", "2026-11-28")).toBe("3:06 PM");
    expect(formatTime("2026-11-28T03:30:00Z", "2026-11-28")).toBe("27 Nov, 10:30 PM");
  });

  it("steps over a month end and over the day the clocks change", () => {
    expect(addDays("2026-11-30", 1)).toBe("2026-12-01");
    expect(addDays("2026-11-01", -1)).toBe("2026-10-31");
    expect(addDays("2026-03-08", 1)).toBe("2026-03-09");
  });
});

describe("small words", () => {
  it("says how long ago in the largest unit that fits", () => {
    const now = new Date("2026-11-28T20:00:00Z");
    expect(formatAgo("2026-11-28T19:59:40Z", now)).toBe("just now");
    expect(formatAgo("2026-11-28T19:37:00Z", now)).toBe("23 min ago");
    expect(formatAgo("2026-11-28T14:00:00Z", now)).toBe("6 h ago");
    expect(formatAgo("2026-11-24T20:00:00Z", now)).toBe("4 days ago");
  });

  it("says a schedule in words", () => {
    expect(cronWords("* * * * *")).toBe("Every minute");
    expect(cronWords("*/5 * * * *")).toBe("Every 5 minutes");
    expect(cronWords("10-59/30 * * * *")).toBe("Every 30 minutes");
    expect(cronWords("15 6 * * *")).toBe("Every day at 6:15 AM");
    expect(cronWords("30 4 * * *")).toBe("Every day at 4:30 AM");
    expect(cronWords("0 9 * * 1")).toBe("0 9 * * 1"); // not a pattern we use: shown as written
  });

  it("writes vendor and type names the way people do", () => {
    expect(label("x")).toBe("X");
    expect(label("tiktok")).toBe("TikTok");
    expect(label("new_subscription")).toBe("New subscription");
    expect(label("needs_reconnect")).toBe("Needs reconnect");
  });
});
