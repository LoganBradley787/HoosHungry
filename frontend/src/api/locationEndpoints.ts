import apiClient from "./client";

export type LocationKind =
  | "dining_hall"
  | "cafe"
  | "counter"
  | "brand"
  | "market"
  | "convenience"
  | "food_truck"
  | "other";

export interface LocationPeriod {
  key: string;
  name: string;
  start_time: string | null;
  end_time: string | null;
  has_items: boolean;
}

export interface LocationToday {
  // False when there is no data for today: the other fields are then null
  // and `periods` is empty.
  loaded: boolean;
  is_closed: boolean | null;
  is_24_hours: boolean | null;
  open_time: string | null;
  close_time: string | null;
  periods: LocationPeriod[];
}

export interface LocationMenuLink {
  label: string;
  url: string;
}

export interface DiningLocation {
  // "ohill", "newcomb" and "runk" for the dining halls; a longer slug for
  // every other place.
  key: string;
  name: string;
  kind: LocationKind;
  address: string | null;
  description: string | null;
  has_menu: boolean;
  menu_links: LocationMenuLink[];
  today: LocationToday;
  // Null when today's data is not loaded.
  is_open_now: boolean | null;
}

export interface LocationsResponse {
  date: string;
  locations: DiningLocation[];
}

export const getLocations = async (
  date?: string
): Promise<LocationsResponse> => {
  const response = await apiClient.get("/locations/", {
    params: date ? { date } : undefined,
  });
  return response.data;
};
