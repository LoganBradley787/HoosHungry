import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError

from api.importers import add_site_location, load_hall_day, load_location_hours, location_entry, site_has_menu
from api.models import DiningHall
from api.scrapers import HALLS, LOCATIONS, DiningHubClient, fetch_menus

logger = logging.getLogger(__name__)

CAMPUS_TZ = ZoneInfo("America/New_York")


def _hhmm(value) -> str:
    return value.strftime("%H:%M")


class Command(BaseCommand):
    help = "Load menus and hours from the UVA dining site (the three halls, today, by default)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--hall",
            help="Load a single location instead of the three halls: a hall name "
                 "(ohill, newcomb, runk) or the site url key of any location",
        )
        parser.add_argument(
            "--all-locations",
            action="store_true",
            help="Load every location on the site: hours from one request for all of "
                 "them, then one request each to check for a menu, then the menus. "
                 "Locations new on the site are added",
        )
        parser.add_argument(
            "--hours-only",
            action="store_true",
            help="Load hours only; menus already stored, and the stored menu flags, "
                 "are left alone",
        )
        parser.add_argument(
            "--max-requests",
            type=int,
            help="Stop sending requests to the dining site after this many",
        )
        parser.add_argument(
            "--date",
            type=date.fromisoformat,
            help="First date to load, as YYYY-MM-DD (default: today in Charlottesville)",
        )
        parser.add_argument(
            "--days",
            type=int,
            default=1,
            help="Number of consecutive dates to load, starting at --date (default: 1)",
        )
        parser.add_argument(
            "--pause",
            type=float,
            default=1.0,
            help="Seconds to wait between requests to the dining site (default: 1)",
        )

    def handle(self, *args, **options):
        all_locations = bool(options.get("all_locations"))
        if options.get("hall") and all_locations:
            raise CommandError("--hall and --all-locations cannot be used together")
        if all_locations:
            keys = [entry["key"] for entry in LOCATIONS]
        elif options.get("hall"):
            try:
                keys = [location_entry(options["hall"])["key"]]
            except ValueError:
                raise CommandError(
                    f"Unknown location '{options['hall']}'. Options: "
                    + ", ".join(entry["key"] for entry in LOCATIONS)
                ) from None
        else:
            keys = list(HALLS)
        first_day = options.get("date") or datetime.now(CAMPUS_TZ).date()
        if options["days"] < 1:
            raise CommandError("--days must be at least 1")
        days = [first_day + timedelta(days=n) for n in range(options["days"])]
        hours_only = bool(options.get("hours_only"))

        client_options = {"pause": options["pause"]}
        if options.get("max_requests") is not None:
            client_options["max_requests"] = options["max_requests"]
        client = DiningHubClient(**client_options)
        failures = []

        # The hours of every location come in one answer. It is only asked for
        # when it saves requests: for all locations, or for hours alone.
        listing = None
        if all_locations or hours_only:
            try:
                listing = client.get_locations()
            except Exception as exc:
                if all_locations:
                    self.stdout.write(f"Requests made: {client.request_count}")
                    raise CommandError(f"could not load the list of locations: {exc}") from exc
                listing = None  # fall back to one request per location

        # The site's list is the list of locations: new ones are added, and
        # ones that left the site keep their rows.
        before = dict(DiningHall.objects.values_list("name", "has_menu"))
        new_keys, missing = [], []
        if all_locations:
            known = {entry["url_key"] for entry in LOCATIONS}
            new_keys = [url_key for url_key in listing if url_key not in known]
            missing = [entry["key"] for entry in LOCATIONS if entry["url_key"] not in listing]
            keys = [key for key in keys if key not in missing] + new_keys
            for url_key in new_keys:
                name = ((listing[url_key].get("aemAttributes") or {}).get("name") or url_key)
                logger.warning("New location on the dining site: %s (%s)", url_key, name)
                self.stdout.write(self.style.WARNING(f"New location on the dining site: {url_key} ({name})"))
            for key in missing:
                logger.warning("Location no longer on the dining site: %s (row kept)", key)
                self.stdout.write(self.style.WARNING(f"{key}: no longer in the site's list of locations; its row is kept"))

        checked = {}  # key -> whether the site says it has a menu
        for key in keys:
            url_key = key if key in new_keys else location_entry(key)["url_key"]

            # The location's own answer says whether it has a menu, and holds
            # what loading the menu needs. Hours alone come from the list.
            location, has_menu = None, None
            if not hours_only or listing is None:
                try:
                    location = client.get_location(url_key)
                except Exception as exc:
                    failures.append(f"{key}: {exc}")
                    if listing is None or url_key not in listing:
                        self.stderr.write(self.style.ERROR(f"{key}: could not load hall details: {exc}"))
                        continue
                    # The hours can still be loaded; the stored menu flag stays.
                    self.stderr.write(self.style.ERROR(f"{key}: could not check for a menu: {exc}"))
                else:
                    if not hours_only:
                        has_menu = checked[key] = site_has_menu(location)
            if location is None:
                location = listing.get(url_key)
                if location is None:
                    failures.append(f"{key}: not in the site's list of locations")
                    self.stderr.write(self.style.ERROR(f"{key}: not in the site's list of locations"))
                    continue
            if key in new_keys:
                add_site_location(url_key, listing[url_key], location)
            with_menu = bool(has_menu)

            for day in days:
                try:
                    if with_menu:
                        # Fetch everything first, so a failed request never
                        # leaves a half-updated day in the database.
                        menus = fetch_menus(client, key, day, location)
                        summary = load_hall_day(key, day, location, menus, has_menu)
                    else:
                        summary = load_location_hours(key, day, location, has_menu)
                except Exception as exc:
                    failures.append(f"{key} {day}: {exc}")
                    self.stderr.write(self.style.ERROR(f"{key} {day}: {exc}"))
                    if with_menu and listing and url_key in listing:
                        try:  # keep the hours even when the menu failed
                            self._print_summary(load_location_hours(key, day, listing[url_key], has_menu), False)
                        except Exception as hours_exc:
                            self.stderr.write(self.style.ERROR(f"{key} {day}: hours: {hours_exc}"))
                    continue
                self._print_summary(summary, with_menu)

        if all_locations or checked:
            self._print_menu_changes(checked, before, new_keys, missing)
        self.stdout.write(f"Requests made: {client.request_count}")
        logger.info("Menu load finished: %d request(s), %d failure(s)", client.request_count, len(failures))
        if failures:
            for failure in failures:
                self.stderr.write(self.style.ERROR(f"failed: {failure}"))
            raise CommandError(f"{len(failures)} hall/date load(s) failed")

    def _print_menu_changes(self, checked, before, new_keys, missing):
        """What the menu check found, compared with the last load."""
        def names(keys):
            return ", ".join(keys) if keys else "none"

        with_menu = [key for key, has in checked.items() if has]
        gained = [k for k, has in checked.items() if has and k in before and not before[k]]
        lost = [k for k, has in checked.items() if not has and k in before and before[k]]
        defaults = {entry["key"]: entry["has_menu"] for entry in LOCATIONS}
        differs = [
            f"{k} ({'menu' if has else 'no menu'})"
            for k, has in checked.items() if k in defaults and defaults[k] != has
        ]
        self.stdout.write(f"Menu check: {len(checked)} location(s) checked, {len(with_menu)} with a menu: {names(with_menu)}")
        self.stdout.write(f"Gained a menu since the last load: {names(gained)}")
        self.stdout.write(f"Lost its menu since the last load: {names(lost)}")
        self.stdout.write(f"Different from the registry's default: {names(differs)}")
        self.stdout.write(f"New locations: {names(new_keys)}")
        self.stdout.write(f"Missing from the site (rows kept): {names(missing)}")
        for key in gained:
            logger.info("%s now has a menu on the dining site", key)
        for key in lost:
            logger.info("%s no longer has a menu on the dining site", key)

    def _print_summary(self, summary, with_menu=True):
        if not with_menu:
            if summary["is_24_hours"]:
                hours = "open 24 hours"
            elif summary["is_closed"]:
                hours = "closed"
            else:
                hours = f"open {_hhmm(summary['open_time'])}-{_hhmm(summary['close_time'])}"
            self.stdout.write(self.style.SUCCESS(f"{summary['hall']} {summary['date']}: {hours} (hours only)"))
            return
        if summary["periods"]:
            hours = f"open {_hhmm(summary['open_time'])}-{_hhmm(summary['close_time'])}"
        else:
            hours = "no menus (closed)"
        self.stdout.write(self.style.SUCCESS(f"{summary['hall']} {summary['date']}: {hours}"))
        for period in summary["periods"]:
            when = (
                f"{_hhmm(period['start_time'])}-{_hhmm(period['end_time'])}"
                if period["hours_known"]
                else "hours not listed"
            )
            line = (
                f"  {period['name']} ({when}): "
                f"{period['stations']} stations, {period['items']} items"
            )
            if period["missing"]:
                line += f", {period['missing']} listed item(s) without details skipped"
            self.stdout.write(line)
        if summary["empty"]:
            self.stdout.write(f"  no menu: {', '.join(summary['empty'])}")
