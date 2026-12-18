import { useEffect, useState } from "react";
import { menuAPI } from "../api/endpoints";
import type { PeriodOption } from "../api/endpoints";

export interface PeriodTimes {
  key: string;
  start_time?: string | null;
  end_time?: string | null;
}

// "11:00:00" or "11:00" (optionally with AM/PM) as minutes after midnight.
function toMinutes(value?: string | null): number | null {
  if (!value) return null;
  const match = /^\s*(\d{1,2}):(\d{2})(?::\d{2})?\s*([AaPp][Mm])?/.exec(value);
  if (!match) return null;
  let hours = Number(match[1]);
  const minutes = Number(match[2]);
  const meridiem = match[3]?.toLowerCase();
  if (meridiem === "pm" && hours < 12) hours += 12;
  if (meridiem === "am" && hours === 12) hours = 0;
  return hours * 60 + minutes;
}

// The dining locations keep Eastern time, whatever the browser's zone is.
function nowMinutesEastern(): number {
  const parts = new Intl.DateTimeFormat("en-US", {
    timeZone: "America/New_York",
    hour: "2-digit",
    minute: "2-digit",
    hourCycle: "h23",
  }).formatToParts(new Date());
  const part = (type: string) =>
    Number(parts.find((p) => p.type === type)?.value ?? 0);
  return part("hour") * 60 + part("minute");
}

/**
 * The period to open on: the one in progress now, else the next one today,
 * else the first available. `times` supplies start and end times for periods
 * that do not carry their own (matched by key).
 */
export function pickCurrentPeriod(
  periods: PeriodOption[],
  times: PeriodTimes[] = [],
  nowMinutes: number = nowMinutesEastern()
): string {
  if (periods.length === 0) return "";

  const spans: { key: string; start: number; end: number }[] = [];
  for (const p of periods) {
    const t = times.find((x) => x.key === p.key);
    const start = toMinutes(p.start_time ?? t?.start_time);
    const end = toMinutes(p.end_time ?? t?.end_time);
    // Equal start and end means the times are not set.
    if (start === null || end === null || start === end) continue;
    spans.push({ key: p.key, start, end: end < start ? end + 1440 : end });
  }

  const inProgress = spans.find(
    (s) => nowMinutes >= s.start && nowMinutes < s.end
  );
  if (inProgress) return inProgress.key;

  const upcoming = spans
    .filter((s) => s.start > nowMinutes)
    .sort((a, b) => a.start - b.start)[0];
  if (upcoming) return upcoming.key;

  return periods[0].key;
}

export interface UseAvailablePeriodsResult {
  periods: PeriodOption[];
  loading: boolean;
  error: string | null;
  currentHall: string | null;
}

export function useAvailablePeriods(
  hall: string
): UseAvailablePeriodsResult {
  const [periods, setPeriods] = useState<PeriodOption[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [currentHall, setCurrentHall] = useState<string | null>(null); // ADD THIS

  useEffect(() => {
    setLoading(true);
    setCurrentHall(null); // Clear current hall when fetching
    menuAPI
      .getAvailablePeriods(hall)
      .then((res) => {
        setPeriods(res.periods);
        setCurrentHall(hall); // Set current hall after success
        setError(null);
      })
      .catch((err) => {
        setError(err.message || "Failed to load available periods");
        setPeriods([]);
        setCurrentHall(null);
      })
      .finally(() => setLoading(false));
  }, [hall]);

  return { periods, loading, error, currentHall }; // Return currentHall
}
