import { useCallback, useEffect, useState } from "react";
import { getLocations } from "../api/locationEndpoints";
import type { DiningLocation } from "../api/locationEndpoints";
import { apiErrorMessage } from "../api/client";

export interface UseLocationsResult {
  locations: DiningLocation[];
  date: string | null;
  loading: boolean;
  error: string | null;
  refetch: () => void;
}

export function useLocations(): UseLocationsResult {
  const [locations, setLocations] = useState<DiningLocation[]>([]);
  const [date, setDate] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [requestId, setRequestId] = useState(0);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    getLocations()
      .then((res) => {
        if (cancelled) return;
        setLocations(res.locations ?? []);
        setDate(res.date ?? null);
        setError(null);
      })
      .catch((err) => {
        if (cancelled) return;
        setError(apiErrorMessage(err) || "Failed to load locations");
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, [requestId]);

  const refetch = useCallback(() => setRequestId((n) => n + 1), []);

  return { locations, date, loading, error, refetch };
}
