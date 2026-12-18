import React, { useState, useMemo, useEffect } from "react";
import { useNavigate, useSearchParams } from "react-router-dom";
import { useMenuData } from "../hooks/useMenuData";
import Navigation from "../components/common/Navigation";
import PillButton from "../components/menu/PillButton";
import StationSection from "../components/menu/StationSection";
import SearchFilter from "../components/menu/SearchFilter";
import { useAvailablePeriods, pickCurrentPeriod } from "../hooks/useAvailablePeriods";
import { useLocations } from "../hooks/useLocations";
import { formatRange } from "../components/locations/locationFormat";
import { hasUnknownAllergens } from "../api/endpoints";
import type { MenuItem } from "../api/endpoints";
import ItemDetailsPanel from "../components/menu/ItemDetailsPanel";
import AddToPlanPopup from "../components/menu/AddToPlanPopup";
import { useFavorites } from "../hooks/useFavorites";
import { useRatings } from "../hooks/useRatings";
import { useAuth } from "../contexts/AuthContext";
import { accountAPI } from "../api/accountEndpoints";
import type { UserProfile } from "../api/accountEndpoints";

// The dining halls keep their short labels; every other place uses the name
// the API gives it. Also the fallback list when the locations request fails.
const HALL_LABELS: Record<string, string> = {
  ohill: "OHill",
  newcomb: "Newcomb",
  runk: "Runk",
};
const FALLBACK_HALLS = Object.keys(HALL_LABELS).map((key) => ({
  key,
  name: HALL_LABELS[key],
}));

export default function Menu() {
  // "View menu" on the Open Now page links here with ?hall=<key>.
  const [searchParams] = useSearchParams();
  const [hall, setHall] = useState<string>(
    () => searchParams.get("hall") || "ohill"
  );
  const [period, setPeriod] = useState<string>("");
  // The location the current period was picked for; the menu waits for it.
  const [periodHall, setPeriodHall] = useState<string | null>(null);
  const [selectedItem, setSelectedItem] = useState<MenuItem | null>(null);
  const [addToPlanItem, setAddToPlanItem] = useState<MenuItem | null>(null);
  const [isDetailsOpen, setIsDetailsOpen] = useState(false);
  const [searchTerm, setSearchTerm] = useState("");
  const [filters, setFilters] = useState<{
    allergens: string[];
    excludeAllergens: boolean;
  }>({ allergens: [], excludeAllergens: true });
  const [showContent, setShowContent] = useState(false);
  const [showTitle, setShowTitle] = useState(false);
  const [selectedStation, setSelectedStation] = useState<string | null>(null);
  const [showFavLoginPrompt, setShowFavLoginPrompt] = useState(false);
  const { token } = useAuth();
  const [extProfile, setExtProfile] = useState<UserProfile | null>(null);
  const navigate = useNavigate();
  const { favorites, toggleFavorite, isFavorite } = useFavorites();
  const { getRating, submitVote, removeVote } = useRatings(hall);

  const handleVote = (item_name: string, isUpvote: boolean | null) => {
    if (!token) { setShowFavLoginPrompt(true); return; }
    if (isUpvote === null) {
      removeVote(item_name);
    } else {
      submitVote(item_name, isUpvote);
    }
  };

  const {
    locations,
    loading: loadingLocations,
    error: locationsError,
  } = useLocations();

  // Places with a menu: the dining halls first, then everything else. Falls
  // back to the three halls while loading or if the request fails.
  const { hallPlaces, otherPlaces } = useMemo(() => {
    const withMenu = locationsError ? [] : locations.filter((l) => l.has_menu);
    if (withMenu.length === 0) {
      return { hallPlaces: FALLBACK_HALLS, otherPlaces: [] };
    }
    const isHall = (l: { key: string; kind: string }) =>
      l.kind === "dining_hall" || l.key in HALL_LABELS;
    return {
      hallPlaces: withMenu
        .filter(isHall)
        .map((l) => ({ key: l.key, name: HALL_LABELS[l.key] ?? l.name })),
      otherPlaces: withMenu
        .filter((l) => !isHall(l))
        .map((l) => ({ key: l.key, name: l.name })),
    };
  }, [locations, locationsError]);

  const location = useMemo(
    () => locations.find((l) => l.key === hall) ?? null,
    [locations, hall]
  );
  const notLoadedToday = location !== null && !location.today.loaded;
  const closedToday =
    location !== null && location.today.loaded && location.today.is_closed === true;

  const {
    periods: availablePeriods,
    loading: loadingPeriods,
    currentHall,
  } = useAvailablePeriods(hall);

  // When the page loads or the location changes, open on the period that is
  // in progress now, else the next one today, else the first available.
  useEffect(() => {
    if (currentHall !== hall || periodHall === hall) return;
    if (loadingLocations || availablePeriods.length === 0) return;
    setPeriod(pickCurrentPeriod(availablePeriods, location?.today.periods));
    setPeriodHall(hall);
  }, [availablePeriods, currentHall, hall, periodHall, loadingLocations, location]);

  const { data, loading, error } = useMenuData({
    hall,
    period,
    skip:
      currentHall !== hall || // Skip if periods don't match current hall
      periodHall !== hall || // Skip until the period is picked for this hall
      closedToday ||
      availablePeriods.length === 0 ||
      !availablePeriods.some((p) => p.key === period),
  });

  // Header times as "7:00 AM to 8:00 PM"; empty when the times are not set.
  const hallHours = location?.today.is_24_hours
    ? "Open 24 hours"
    : formatRange(data?.hall_hours.open_time, data?.hall_hours.close_time);
  const periodHours = formatRange(data?.period.start_time, data?.period.end_time);

  // Trigger animation when data changes
  useEffect(() => {
    if (data && !loading) {
      setShowContent(false);
      // Small delay to ensure clean transition
      setTimeout(() => setShowContent(true), 50);
    }
  }, [data, loading, hall, period]);

  useEffect(() => {
    const t = setTimeout(() => setShowTitle(true), 200);
    return () => clearTimeout(t);
  }, []);

  useEffect(() => {
    if (token) {
      accountAPI.getProfile().then(setExtProfile).catch(() => {});
    } else {
      setExtProfile(null);
    }
  }, [token]);

  useEffect(() => {
    setSelectedStation(null);
  }, [hall, period, searchTerm, filters]);

  // Filter stations and menu items
  const { filteredStations, hiddenUnknownAllergens } = useMemo(() => {
    if (!data) return { filteredStations: [], hiddenUnknownAllergens: 0 };

    // Excluding an allergen also hides items whose allergens are not listed;
    // this counts the ones hidden for that reason alone.
    let hiddenUnknown = 0;
    const excluding = filters.allergens.length > 0 && filters.excludeAllergens;

    const stations = data.period.stations
      .map((station) => {
        const filteredItems = station.menu_items.filter((item) => {
          // Search filter
          if (searchTerm) {
            const searchLower = searchTerm.toLowerCase();
            const matchesName = item.item_name
              .toLowerCase()
              .includes(searchLower);
            const matchesDescription = item.item_description
              ?.toLowerCase()
              .includes(searchLower);
            const matchesIngredients = item.ingredients
              ?.toLowerCase()
              .includes(searchLower);

            if (!matchesName && !matchesDescription && !matchesIngredients) {
              return false;
            }
          }

          // Allergen filter
          if (filters.allergens.length > 0) {
            const itemAllergens = item.allergens.map((a) => a.name);
            const hasSelectedAllergen = filters.allergens.some((allergen) =>
              itemAllergens.includes(allergen)
            );

            if (filters.excludeAllergens) {
              // Exclude mode: hide items with selected allergens
              if (hasSelectedAllergen) return false;
            } else {
              // Include mode: show only items with selected allergens
              if (!hasSelectedAllergen) return false;
            }
          }

          // Dietary preference auto-filter from user profile
          if (extProfile?.is_vegan && !item.is_vegan) return false;
          if (extProfile?.is_vegetarian && !extProfile.is_vegan && !item.is_vegetarian) return false;
          if (extProfile?.is_gluten_free && item.is_gluten) return false;

          if (excluding && hasUnknownAllergens(item)) {
            hiddenUnknown += 1;
            return false;
          }

          return true;
        });

        return {
          ...station,
          menu_items: filteredItems,
        };
      })
      .filter((station) => station.menu_items.length > 0); // Remove empty stations

    return { filteredStations: stations, hiddenUnknownAllergens: hiddenUnknown };
  }, [data, searchTerm, filters, extProfile]);

  const sortedStations = useMemo(() => {
    if (!selectedStation) return filteredStations;
    const idx = filteredStations.findIndex((s) => s.name === selectedStation);
    if (idx <= 0) return filteredStations; // not found or already first
    return [
      filteredStations[idx],
      ...filteredStations.slice(0, idx),
      ...filteredStations.slice(idx + 1),
    ];
  }, [filteredStations, selectedStation]);

  const favoritesStation = useMemo(() => {
    if (!data || favorites.size === 0) return null;
    const favItems = data.period.stations
      .flatMap(s => s.menu_items)
      .filter(item => favorites.has(item.item_name));
    if (favItems.length === 0) return null;
    return { id: -1, name: "Favorites", number: "0", menu_items: favItems };
  }, [data, favorites]);

  const displayStations = useMemo(() => {
    if (!selectedStation && favoritesStation) return [favoritesStation, ...sortedStations];
    return sortedStations;
  }, [sortedStations, selectedStation, favoritesStation]);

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
              transition: "opacity 700ms cubic-bezier(0.4, 0, 0.2, 1), transform 700ms cubic-bezier(0.4, 0, 0.2, 1), filter 700ms cubic-bezier(0.4, 0, 0.2, 1)",
            }}
          >
            Menu
          </h1>
          {data && (
            <p
              className="font-mono-data mt-2"
              style={{
                fontSize: "0.7rem",
                color: "rgba(255,255,255,0.45)",
                letterSpacing: "0.05em",
                opacity: showContent ? 1 : 0,
                transform: showContent ? "translateY(0)" : "translateY(12px)",
                filter: showContent ? "blur(0px)" : "blur(6px)",
                transition: "opacity 500ms cubic-bezier(0.4, 0, 0.2, 1), transform 500ms cubic-bezier(0.4, 0, 0.2, 1), filter 500ms cubic-bezier(0.4, 0, 0.2, 1)",
              }}
            >
              {data.day_name}, {data.date}
              {hallHours && (
                <>
                  <span style={{ margin: "0 0.5em", opacity: 0.5 }}>·</span>
                  {location?.today.is_24_hours ? hallHours : `Hours ${hallHours}`}
                </>
              )}
              <span style={{ margin: "0 0.5em", opacity: 0.5 }}>·</span>
              {data.period.name} {periodHours}
            </p>
          )}
        </div>
      </div>

      {/* Main Content */}
      <div className="max-w-7xl mx-auto px-4 sm:px-6 lg:px-8 py-6 sm:py-8">
        {/* Location picker: dining halls first, then the other places with menus */}
        <div className="flex flex-col sm:flex-row gap-x-10 gap-y-4 mb-5">
          <div className="flex-shrink-0">
            {otherPlaces.length > 0 && (
              <div className="section-header-label mb-2">Dining halls</div>
            )}
            <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
              {hallPlaces.map((p) => (
                <PillButton key={p.key} active={hall === p.key} onClick={() => setHall(p.key)}>
                  {p.name}
                </PillButton>
              ))}
            </div>
          </div>
          {otherPlaces.length > 0 && (
            <div className="min-w-0">
              <div className="section-header-label mb-2">Cafes and counters</div>
              <div className="flex flex-wrap items-end gap-x-5 gap-y-2">
                {otherPlaces.map((p) => (
                  <PillButton key={p.key} active={hall === p.key} onClick={() => setHall(p.key)}>
                    {p.name}
                  </PillButton>
                ))}
              </div>
            </div>
          )}
        </div>

        {/* Control Row */}
        <div
          className="flex items-center justify-between gap-4 mb-8 pb-4"
          style={{ borderBottom: "1px solid var(--rule)" }}
        >
          {/* Periods — horizontal scroll on overflow */}
          <div
            className="hide-scrollbar flex items-end gap-5 overflow-x-auto min-w-0 pr-4"
            style={{ scrollbarWidth: "none" }}
          >
            {loadingPeriods ? (
              <span className="text-xs" style={{ color: "var(--ink-muted)" }}>…</span>
            ) : closedToday || availablePeriods.length === 0 ? (
              <span className="text-xs font-medium" style={{ color: "var(--orange)" }}>
                {notLoadedToday ? "No menu posted today" : "Closed today"}
              </span>
            ) : (
              availablePeriods.map((p) => (
                <PillButton
                  key={p.key}
                  active={period === p.key}
                  onClick={() => setPeriod(p.key)}
                  style={{ fontSize: "0.6rem" }}
                >
                  {p.name}
                </PillButton>
              ))
            )}
          </div>

          {/* Search + Filter */}
          <div className="flex-shrink-0">
            <SearchFilter onSearchChange={setSearchTerm} onFilterChange={setFilters} />
          </div>
        </div>

        {/* Loading State */}
        {loading && (
          <div className="flex items-center justify-center py-20">
            <div className="text-lg sm:text-xl animate-pulse" style={{ color: "var(--ink-muted)" }}>
              Loading menu...
            </div>
          </div>
        )}

        {/* Error State */}
        {error && (
          <div className="p-4 sm:p-6 text-center animate-fadeIn" style={{ border: "1px solid #FECACA", borderRadius: "8px", backgroundColor: "#FEF2F2" }}>
            <p className="text-red-600 font-semibold mb-2 text-sm sm:text-base">
              Error loading menu
            </p>
            <p className="text-red-500 text-xs sm:text-sm">{error}</p>
          </div>
        )}

        {/* Menu Content with staggered animations */}
        {data && !loading && !error && showContent && (
          <>
            {/* Station selector bar */}
            {filteredStations.length > 1 && (
              <div
                className="hide-scrollbar flex items-center gap-6 overflow-x-auto pb-1 mb-6 animate-slideInStagger"
                style={{
                  animationDelay: "80ms",
                  scrollbarWidth: "none",
                  msOverflowStyle: "none",
                } as React.CSSProperties}
              >
                <button
                  className={`tab-link ${selectedStation === null ? "active" : ""}`}
                  onClick={() => setSelectedStation(null)}
                >
                  All
                </button>
                {filteredStations.map((station) => (
                  <button
                    key={station.id}
                    className={`tab-link ${selectedStation === station.name ? "active" : ""}`}
                    onClick={() => setSelectedStation(station.name)}
                  >
                    {station.name}
                  </button>
                ))}
              </div>
            )}

            {/* Show results count if filtering */}
            {(searchTerm || filters.allergens.length > 0) && (
              <div
                className="mb-4 text-xs sm:text-sm animate-slideInStagger"
                style={{ color: "var(--ink-muted)", animationDelay: "100ms" }}
              >
                Found{" "}
                {filteredStations.reduce(
                  (acc, s) => acc + s.menu_items.length,
                  0
                )}{" "}
                items
                {searchTerm && ` matching "${searchTerm}"`}
              </div>
            )}

            {/* Items hidden by an allergen exclusion because their allergens are unknown */}
            {hiddenUnknownAllergens > 0 && (
              <div
                className="mb-4 text-xs sm:text-sm animate-slideInStagger"
                style={{ color: "var(--ink-muted)", animationDelay: "100ms" }}
              >
                {hiddenUnknownAllergens === 1
                  ? "1 item hidden because its allergens are not listed"
                  : `${hiddenUnknownAllergens} items hidden because their allergens are not listed`}
              </div>
            )}

            {/* Stations - each appears with increasing delay */}
            {displayStations.length > 0 ? (
              displayStations.map((station, index) => (
                <div
                  key={station.id}
                  className="animate-slideInStagger"
                  style={{ animationDelay: `${(index + 1) * 100}ms` }}
                >
                  <StationSection
                    station={station}
                    onDetails={(item) => {
                      setSelectedItem(item);
                      setIsDetailsOpen(true);
                    }}
                    onAddToPlan={(item) => setAddToPlanItem(item)}
                    onFavorite={(item) => {
                      if (!token) { setShowFavLoginPrompt(true); return; }
                      toggleFavorite(item.item_name);
                    }}
                    isFavorite={isFavorite}
                    getRating={getRating}
                    onVote={handleVote}
                  />
                </div>
              ))
            ) : (
              <div
                className="p-8 sm:p-12 text-center animate-fadeIn"
                style={{
                  backgroundColor: "var(--warm-white)",
                  border: "1px solid var(--rule)",
                  borderRadius: "8px",
                }}
              >
                <p className="text-base sm:text-lg" style={{ color: "var(--ink-muted)" }}>
                  No items found matching your criteria
                </p>
                <button
                  onClick={() => {
                    setSearchTerm("");
                    setFilters({ allergens: [], excludeAllergens: true });
                  }}
                  className="mt-4 px-5 py-2 text-sm font-medium text-white transition-opacity hover:opacity-90"
                  style={{ backgroundColor: "var(--orange)", borderRadius: "4px" }}
                >
                  Clear Filters
                </button>
              </div>
            )}
          </>
        )}
      </div>
      {isDetailsOpen && selectedItem && (
        <ItemDetailsPanel
          item={selectedItem}
          onClose={() => setIsDetailsOpen(false)}
          ratingData={getRating(selectedItem.item_name)}
          onVote={(isUpvote) => handleVote(selectedItem.item_name, isUpvote)}
        />
      )}
      {addToPlanItem && (
        <AddToPlanPopup
          item={addToPlanItem}
          stationMealType={period}
          onClose={() => setAddToPlanItem(null)}
        />
      )}
      {showFavLoginPrompt && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/20">
          <div className="absolute inset-0" onClick={() => setShowFavLoginPrompt(false)} />
          <div
            className="relative w-full max-w-md p-8 animate-fadeIn"
            style={{
              backgroundColor: "var(--warm-white)",
              border: "1px solid var(--rule)",
              borderRadius: "8px",
              boxShadow: "0 8px 40px rgba(26,18,8,0.12)",
            }}
          >
            <button
              className="absolute top-4 right-5 text-gray-400 hover:text-gray-600 text-2xl"
              onClick={() => setShowFavLoginPrompt(false)}
            >
              ×
            </button>
            <h2 className="font-display italic text-2xl mb-2" style={{ color: "var(--ink)" }}>Log In Required</h2>
            <p className="text-sm mb-6" style={{ color: "var(--ink-muted)" }}>
              You must be logged in to save favorites or rate items.
            </p>
            <div className="flex justify-end gap-3 mt-8">
              <button
                className="px-4 py-2 text-sm transition-colors"
                style={{ color: "var(--ink-muted)", background: "none", border: "none", cursor: "pointer" }}
                onClick={() => setShowFavLoginPrompt(false)}
              >
                Cancel
              </button>
              <button
                className="px-5 py-2 text-sm text-white transition-opacity hover:opacity-90"
                style={{ backgroundColor: "var(--orange)", borderRadius: "4px" }}
                onClick={() => navigate("/login")}
              >
                Log In
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
