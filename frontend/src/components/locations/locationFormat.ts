import type { DiningLocation, LocationKind } from "../../api/locationEndpoints";

export type LocationStatus = "open" | "open_24" | "closed" | "not_loaded" | "unknown";

export const STATUS_LABELS: Record<LocationStatus, string> = {
  open: "Open",
  open_24: "Open 24 hours",
  closed: "Closed",
  not_loaded: "Hours not loaded",
  unknown: "Status unknown",
};

export function statusOf(location: DiningLocation): LocationStatus {
  const { today, is_open_now } = location;
  if (!today.loaded) return "not_loaded";
  if (today.is_closed) return "closed";
  if (today.is_24_hours) return "open_24";
  if (is_open_now === true) return "open";
  if (is_open_now === false) return "closed";
  return "unknown";
}

export function isOpen(location: DiningLocation): boolean {
  const status = statusOf(location);
  return status === "open" || status === "open_24";
}

// "07:00:00" -> "7:00 AM". Anything that is not a 24-hour time is returned
// unchanged.
export function formatTime(value: string | null | undefined): string {
  if (!value) return "";
  const match = /^(\d{1,2}):(\d{2})(?::\d{2}(?:\.\d+)?)?$/.exec(value.trim());
  if (!match) return value;
  const hours = Number(match[1]);
  if (hours > 24) return value;
  const suffix = hours % 24 >= 12 ? "PM" : "AM";
  const hour12 = hours % 12 === 0 ? 12 : hours % 12;
  return `${hour12}:${match[2]} ${suffix}`;
}

export function formatRange(
  start: string | null | undefined,
  end: string | null | undefined
): string {
  const from = formatTime(start);
  const to = formatTime(end);
  // The same start and end (the site sends 00:00 to 00:00 for some places)
  // means the times are not set.
  if (from && from === to) return "";
  if (from && to) return `${from} to ${to}`;
  if (from) return `From ${from}`;
  if (to) return `Until ${to}`;
  return "";
}

// Today's hours as one line, or "" when there is nothing to say beyond the
// status label.
export function hoursLine(location: DiningLocation): string {
  const { today } = location;
  if (!today.loaded) return "";
  if (today.is_closed) return "Closed today";
  // The status label already says "Open 24 hours".
  if (today.is_24_hours) return "";
  return formatRange(today.open_time, today.close_time) || "Hours not listed";
}

// "2026-12-18" -> "Friday, December 18"
export function formatDate(value: string | null): string {
  if (!value) return "";
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(value);
  if (!match) return value;
  const date = new Date(Number(match[1]), Number(match[2]) - 1, Number(match[3]));
  return date.toLocaleDateString("en-US", {
    weekday: "long",
    month: "long",
    day: "numeric",
  });
}

export interface LocationGroup {
  id: string;
  title: string;
  kinds: LocationKind[];
}

export const LOCATION_GROUPS: LocationGroup[] = [
  { id: "dining-halls", title: "Dining halls", kinds: ["dining_hall"] },
  { id: "cafes-counters", title: "Cafes and counters", kinds: ["cafe", "counter"] },
  { id: "restaurants-coffee", title: "Restaurants and coffee", kinds: ["brand", "food_truck"] },
  { id: "markets-convenience", title: "Markets and convenience", kinds: ["market", "convenience"] },
  { id: "other", title: "Other", kinds: ["other"] },
];

// Places every location in a group; a kind this page does not know about
// goes under "Other".
export function groupLocations(
  locations: DiningLocation[]
): { group: LocationGroup; locations: DiningLocation[] }[] {
  const known = new Map<string, number>();
  LOCATION_GROUPS.forEach((group, index) => {
    group.kinds.forEach((kind) => known.set(kind, index));
  });
  const buckets: DiningLocation[][] = LOCATION_GROUPS.map(() => []);
  const otherIndex = LOCATION_GROUPS.length - 1;
  for (const location of locations) {
    buckets[known.get(location.kind) ?? otherIndex].push(location);
  }
  return LOCATION_GROUPS.map((group, index) => ({
    group,
    locations: buckets[index],
  })).filter((entry) => entry.locations.length > 0);
}
