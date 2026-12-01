import { afterEach, describe, expect, it, vi } from "vitest";

import { DASH, formatDueIn, formatNumber, formatRelative, sourceLabel, titleCase } from "./format";

describe("format helpers", () => {
  afterEach(() => vi.useRealTimers());

  it("renders missing values as a dash rather than zero", () => {
    expect(formatNumber(null)).toBe(DASH);
    expect(formatNumber(undefined)).toBe(DASH);
    expect(formatNumber(0)).toBe("0");
    expect(formatNumber(3.14159, 2)).toBe("3.14");
  });

  it("describes due dates relative to today", () => {
    expect(formatDueIn(-3)).toBe("3 d overdue");
    expect(formatDueIn(0)).toBe("Due today");
    expect(formatDueIn(5)).toBe("In 5 d");
  });

  it("formats relative times", () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date("2026-01-10T12:00:00Z"));
    expect(formatRelative("2026-01-10T11:59:50Z")).toBe("just now");
    expect(formatRelative("2026-01-10T11:15:00Z")).toBe("45 min ago");
    expect(formatRelative("2026-01-10T02:00:00Z")).toBe("10 h ago");
    expect(formatRelative("2026-01-05T12:00:00Z")).toBe("5 d ago");
    expect(formatRelative(null)).toBe(DASH);
  });

  it("labels data sources so simulated data is never presented as live", () => {
    expect(sourceLabel("simulated")).toBe("Simulated");
    expect(sourceLabel("dataset:cmapss")).toBe("Benchmark dataset (cmapss)");
    expect(sourceLabel("live")).toBe("Live sensors");
    expect(titleCase("critical_failure_risk")).toBe("Critical failure risk");
  });
});
