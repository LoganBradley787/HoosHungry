import logging
from datetime import date, datetime, timedelta
from zoneinfo import ZoneInfo

from django.core.management.base import BaseCommand, CommandError

from api.importers import load_hall_day
from api.scrapers import HALLS, DiningHubClient, fetch_menus, location_url_key

logger = logging.getLogger(__name__)

CAMPUS_TZ = ZoneInfo("America/New_York")


def _hhmm(value) -> str:
    return value.strftime("%H:%M")


class Command(BaseCommand):
    help = "Load dining hall menus from the UVA dining site (all halls, today, by default)"

    def add_arguments(self, parser):
        parser.add_argument(
            "--hall",
            choices=sorted(HALLS),
            help="Load a single hall instead of all of them",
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
        halls = [options["hall"]] if options.get("hall") else list(HALLS)
        first_day = options.get("date") or datetime.now(CAMPUS_TZ).date()
        if options["days"] < 1:
            raise CommandError("--days must be at least 1")
        days = [first_day + timedelta(days=n) for n in range(options["days"])]

        client = DiningHubClient(pause=options["pause"])
        failures = []

        for hall in halls:
            try:
                location = client.get_location(location_url_key(hall))
            except Exception as exc:
                failures.append(f"{hall}: {exc}")
                self.stderr.write(self.style.ERROR(f"{hall}: could not load hall details: {exc}"))
                continue

            for day in days:
                try:
                    # Fetch everything first, so a failed request never leaves
                    # a half-updated day in the database.
                    menus = fetch_menus(client, hall, day, location)
                    summary = load_hall_day(hall, day, location, menus)
                except Exception as exc:
                    failures.append(f"{hall} {day}: {exc}")
                    self.stderr.write(self.style.ERROR(f"{hall} {day}: {exc}"))
                    continue
                self._print_summary(summary)

        self.stdout.write(f"Requests made: {client.request_count}")
        logger.info("Menu load finished: %d failure(s)", len(failures))
        if failures:
            raise CommandError(f"{len(failures)} hall/date load(s) failed")

    def _print_summary(self, summary):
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
