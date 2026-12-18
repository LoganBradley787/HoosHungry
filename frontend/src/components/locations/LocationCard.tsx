import { Link } from "react-router-dom";
import type { DiningLocation } from "../../api/locationEndpoints";
import {
  STATUS_LABELS,
  formatRange,
  hoursLine,
  isOpen,
  statusOf,
} from "./locationFormat";

interface LocationCardProps {
  location: DiningLocation;
}

const linkStyle = {
  color: "var(--orange-deep)",
  textDecoration: "underline",
  textUnderlineOffset: "3px",
};

export default function LocationCard({ location }: LocationCardProps) {
  const status = statusOf(location);
  const open = isOpen(location);
  const hours = hoursLine(location);
  const periods = location.today.periods ?? [];
  const menuLinks = location.menu_links ?? [];
  const hasLinks = location.has_menu || menuLinks.length > 0;
  const hasDetails =
    Boolean(hours) || periods.length > 0 || Boolean(location.address) || hasLinks;

  return (
    <article
      className="p-4 sm:p-5 min-w-0"
      style={{ backgroundColor: "var(--warm-white)" }}
    >
      <div className={`flex justify-between items-start gap-4 ${hasDetails ? "mb-2" : ""}`}>
        <h3
          className="font-display italic text-lg leading-tight min-w-0 break-words"
          style={{ color: "var(--ink)", fontWeight: 500 }}
        >
          {location.name}
        </h3>
        <span
          className="flex-shrink-0 whitespace-nowrap"
          style={{
            fontSize: "0.65rem",
            fontWeight: open ? 600 : 500,
            letterSpacing: "0.12em",
            textTransform: "uppercase",
            color: open ? "var(--orange-deep)" : "var(--ink-muted)",
            paddingTop: "0.3rem",
          }}
        >
          {STATUS_LABELS[status]}
        </span>
      </div>

      {hasDetails && <hr className="editorial-rule mb-3" />}

      {hours && (
        <p className="font-mono-data text-sm" style={{ color: "var(--ink)" }}>
          <span className="sr-only">Today: </span>
          {hours}
        </p>
      )}

      {periods.length > 0 && (
        <ul className="mt-2 space-y-1">
          {periods.map((period) => {
            const range = formatRange(period.start_time, period.end_time);
            return (
              <li
                key={period.key}
                className="flex flex-wrap justify-between gap-x-4 text-xs"
                style={{ color: "var(--ink-muted)" }}
              >
                <span>{period.name}</span>
                {range && <span className="font-mono-data">{range}</span>}
              </li>
            );
          })}
        </ul>
      )}

      {location.address && (
        <p className="text-xs mt-3 break-words" style={{ color: "var(--ink-muted)" }}>
          {location.address}
        </p>
      )}

      {hasLinks && (
        <ul className="flex flex-wrap gap-x-5 gap-y-2 mt-3 text-sm">
          {location.has_menu && (
            <li>
              <Link
                to={`/menu?hall=${encodeURIComponent(location.key)}`}
                style={linkStyle}
              >
                View menu
                <span className="sr-only"> for {location.name}</span>
              </Link>
            </li>
          )}
          {menuLinks.map((link) => (
            <li key={link.url} className="min-w-0 break-words">
              <a
                href={link.url}
                target="_blank"
                rel="noopener noreferrer"
                style={linkStyle}
              >
                {link.label || "Menu"}
                <span className="sr-only">
                  {" "}
                  for {location.name} (opens in a new tab)
                </span>
              </a>
            </li>
          ))}
        </ul>
      )}
    </article>
  );
}
