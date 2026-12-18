import { useEffect, useMemo, useState } from "react";
import Navigation from "../components/common/Navigation";
import LocationCard from "../components/locations/LocationCard";
import {
  formatDate,
  groupLocations,
  isOpen,
} from "../components/locations/locationFormat";
import { useLocations } from "../hooks/useLocations";

export default function Locations() {
  const { locations, date, loading, error, refetch } = useLocations();
  const [openOnly, setOpenOnly] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [showTitle, setShowTitle] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => setShowTitle(true), 200);
    return () => clearTimeout(t);
  }, []);

  const openCount = useMemo(
    () => locations.filter(isOpen).length,
    [locations]
  );

  const visible = useMemo(() => {
    // Lower case without accents, so "cafe" finds "Café".
    const fold = (text: string) =>
      text.normalize("NFD").replace(/[\u0300-\u036f]/g, "").toLowerCase();
    const term = fold(searchTerm.trim());
    return locations.filter((location) => {
      if (openOnly && !isOpen(location)) return false;
      if (term && !fold(location.name).includes(term)) return false;
      return true;
    });
  }, [locations, openOnly, searchTerm]);

  const groups = useMemo(() => groupLocations(visible), [visible]);
  const filtering = openOnly || searchTerm.trim() !== "";
  const hasLocations = locations.length > 0;
  const dateLabel = formatDate(date);

  return (
    <div className="min-h-screen" style={{ backgroundColor: "var(--cream)" }}>
      <Navigation />

      {/* Orange title strip */}
      <div style={{ backgroundColor: "var(--orange-deep)" }}>
        <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-8 sm:py-12">
          <h1
            className="font-display italic"
            style={{
              fontSize: "clamp(3rem, 8vw, 6rem)",
              fontWeight: 300,
              color: "var(--cream-on-orange)",
              opacity: showTitle ? 1 : 0,
              transform: showTitle ? "translateY(0)" : "translateY(50px)",
              filter: showTitle ? "blur(0px)" : "blur(12px)",
              transition:
                "opacity 700ms cubic-bezier(0.4, 0, 0.2, 1), transform 700ms cubic-bezier(0.4, 0, 0.2, 1), filter 700ms cubic-bezier(0.4, 0, 0.2, 1)",
            }}
          >
            Open Now
          </h1>
          <p
            className="font-mono-data mt-2"
            style={{
              fontSize: "0.7rem",
              color: "rgba(255,255,255,0.8)",
              letterSpacing: "0.05em",
            }}
          >
            Every place to eat on Grounds and its hours today
            {dateLabel && (
              <>
                <span style={{ margin: "0 0.5em", opacity: 0.5 }} aria-hidden="true">·</span>
                {dateLabel}
              </>
            )}
          </p>
        </div>
      </div>

      {/* Main Content */}
      <main className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8">
        {/* Control Row */}
        <div
          className="flex flex-wrap items-end justify-between gap-x-6 gap-y-4 mb-8 pb-4"
          style={{ borderBottom: "1px solid var(--rule)" }}
        >
          <div className="flex flex-wrap items-end gap-x-6 gap-y-3 min-w-0">
            <button
              type="button"
              aria-pressed={openOnly}
              onClick={() => setOpenOnly((value) => !value)}
              className={`tab-link ${openOnly ? "active" : ""}`}
            >
              Open now
            </button>
            <p
              className="text-xs"
              role="status"
              style={{ color: "var(--ink-muted)", paddingBottom: "6px" }}
            >
              {hasLocations
                ? `${openCount} of ${locations.length} open now`
                : "\u00a0"}
            </p>
          </div>

          <div className="w-full sm:w-64">
            <label htmlFor="location-search" className="sr-only">
              Search places by name
            </label>
            <input
              id="location-search"
              type="search"
              placeholder="Search places…"
              value={searchTerm}
              onChange={(e) => setSearchTerm(e.target.value)}
              className="w-full"
              style={{
                borderBottom: "1px solid var(--rule)",
                color: "var(--ink)",
                fontFamily: "'DM Sans', sans-serif",
                fontSize: "0.875rem",
                padding: "4px 0",
                backgroundColor: "transparent",
              }}
            />
          </div>
        </div>

        {/* Loading State */}
        {loading && !hasLocations && (
          <div className="flex items-center justify-center py-20" role="status">
            <div className="text-lg sm:text-xl animate-pulse" style={{ color: "var(--ink-muted)" }}>
              Loading locations...
            </div>
          </div>
        )}

        {/* Error State */}
        {error && !loading && (
          <div
            className="p-4 sm:p-6 mb-8 text-center animate-fadeIn"
            role="alert"
            style={{ border: "1px solid #FECACA", borderRadius: "8px", backgroundColor: "#FEF2F2" }}
          >
            <p className="text-red-600 font-semibold mb-2 text-sm sm:text-base">
              Error loading locations
            </p>
            <p className="text-red-500 text-xs sm:text-sm">{error}</p>
            <button
              type="button"
              onClick={refetch}
              className="mt-4 px-5 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90"
              style={{ backgroundColor: "var(--orange)", borderRadius: "4px" }}
            >
              Try again
            </button>
          </div>
        )}

        {/* Empty State: nothing came back */}
        {!loading && !error && !hasLocations && (
          <div
            className="p-8 sm:p-12 text-center animate-fadeIn"
            style={{
              backgroundColor: "var(--warm-white)",
              border: "1px solid var(--rule)",
              borderRadius: "8px",
            }}
          >
            <p className="text-base sm:text-lg" style={{ color: "var(--ink-muted)" }}>
              No locations to show yet
            </p>
          </div>
        )}

        {/* Empty State: filters hide everything */}
        {hasLocations && visible.length === 0 && (
          <div
            className="p-8 sm:p-12 text-center animate-fadeIn"
            style={{
              backgroundColor: "var(--warm-white)",
              border: "1px solid var(--rule)",
              borderRadius: "8px",
            }}
          >
            <p className="text-base sm:text-lg" style={{ color: "var(--ink-muted)" }}>
              {searchTerm.trim()
                ? `No places found matching "${searchTerm.trim()}"`
                : "Nothing is open right now"}
            </p>
            <button
              type="button"
              onClick={() => {
                setSearchTerm("");
                setOpenOnly(false);
              }}
              className="mt-4 px-5 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90"
              style={{ backgroundColor: "var(--orange)", borderRadius: "4px" }}
            >
              Show all places
            </button>
          </div>
        )}

        {/* Groups */}
        {groups.map(({ group, locations: groupItems }) => (
          <section key={group.id} aria-labelledby={`group-${group.id}`} className="mb-10">
            <div className="section-header">
              <h2 id={`group-${group.id}`} className="section-header-label">
                {group.title}
              </h2>
              <div className="section-header-rule" />
              <span
                className="text-xs whitespace-nowrap"
                style={{ color: "var(--ink-muted)", fontFamily: "'DM Sans', sans-serif" }}
              >
                {groupItems.length} {groupItems.length === 1 ? "place" : "places"}
                {filtering ? " shown" : ""}
              </span>
            </div>
            <div
              className="grid grid-cols-1 lg:grid-cols-2 gap-px"
              style={{ backgroundColor: "var(--rule)" }}
            >
              {groupItems.map((location) => (
                <LocationCard key={location.key} location={location} />
              ))}
              {groupItems.length % 2 === 1 && (
                <div
                  className="hidden lg:block"
                  aria-hidden="true"
                  style={{ backgroundColor: "var(--warm-white)" }}
                />
              )}
            </div>
          </section>
        ))}
      </main>
    </div>
  );
}
