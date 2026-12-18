"""Offline tests for the locations that are not dining halls.

They run against trimmed copies of real answers from the site, stored in
``fixtures/dininghub``. No test touches the network.
"""
import copy
import json
from datetime import date, time
from decimal import Decimal
from io import StringIO
from pathlib import Path
from unittest import mock

from django.core.management import call_command
from django.core.management.base import CommandError
from django.test import SimpleTestCase, TestCase

from api import scrapers
from api.hours import hours_for_day, parse_opening_hours
from api.importers import UNKNOWN_ALLERGENS, load_hall_day, load_location_hours, parse_menu, site_has_menu
from api.models import Day, DiningHall, MenuItem, NutritionInfo, Period, Station

FIXTURES = Path(__file__).parent / "fixtures" / "dininghub"
TUESDAY = date(2026, 12, 15)  # inside the special schedule "12/12 - 12/18"
FRIDAY = date(2026, 12, 18)
TERM_DAY = date(2027, 1, 26)  # a Tuesday on the standard schedule, with cafe menus
ALL_DAY = 4

DEN = "the-den"                                # a brand with hours only
GASTONS = "gaston-s-market"                    # a 24-hour market
COMMERCE = "commerce-cafe"                     # "All Day" cafe, names-only items
TORTILLA = "twisted-tortilla-at-the-castle"    # not a hall, with nutrition
MENU_FIXTURES = {COMMERCE, TORTILLA}


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def listing():
    """The getLocations answer as the client returns it: ``{url key: location}``."""
    return {
        entry["commerceAttributes"]["url_key"]: entry
        for entry in fixture("getLocations.json")["data"]["getLocations"]
    }


def location(key):
    return fixture(f"getLocation-{key}.json")["data"]["getLocation"]


def all_day_menu(key):
    return fixture(f"recipes-{key}-2027-01-26-all-day.json")["data"]["getLocationRecipes"]


class RegistryTests(SimpleTestCase):
    def test_every_location_of_the_site_is_listed_once(self):
        self.assertEqual(len(scrapers.LOCATIONS), 36)
        self.assertEqual(len(scrapers.LOCATIONS_BY_KEY), 36)
        self.assertEqual({e["url_key"] for e in scrapers.LOCATIONS}, set(listing()))

    def test_halls_keep_their_short_names(self):
        for name, url_key in scrapers.HALLS.items():
            entry = scrapers.find_location(name)
            self.assertEqual((entry["url_key"], entry["kind"], entry["has_menu"]), (url_key, "dining_hall", True))
        self.assertEqual(scrapers.find_location("ohill")["display_name"], "Observatory Hill Dining Room")

    def test_other_locations_are_keyed_by_url_key(self):
        for entry in scrapers.LOCATIONS:
            if entry["kind"] != "dining_hall":
                self.assertEqual(entry["key"], entry["url_key"])

    def test_lookup_by_key_or_url_key(self):
        self.assertEqual(scrapers.find_location("fresh-food-company")["key"], "newcomb")
        self.assertEqual(scrapers.location_url_key("newcomb"), "fresh-food-company")
        self.assertEqual(scrapers.location_url_key(DEN), DEN)
        with self.assertRaises(ValueError):
            scrapers.location_url_key("nowhere")

    def test_kinds(self):
        kinds = {e["key"]: e["kind"] for e in scrapers.LOCATIONS}
        allowed = {"dining_hall", "cafe", "counter", "brand", "market", "convenience", "food_truck", "other"}
        self.assertLessEqual(set(kinds.values()), allowed)
        self.assertEqual(kinds[DEN], "brand")
        self.assertEqual(kinds["chick-fil-a-at-the-pavilion-xi"], "brand")
        self.assertEqual(kinds[GASTONS], "market")
        self.assertEqual(kinds["daily-dose-self-service-market"], "market")
        self.assertEqual(kinds["supply-1819-at-runk"], "convenience")
        self.assertEqual(kinds["street-eats"], "food_truck")
        self.assertEqual(kinds[COMMERCE], "cafe")
        self.assertEqual(kinds["launch-kitchen"], "counter")

    def test_menu_links(self):
        links = scrapers.find_location(DEN)["menu_links"]
        self.assertEqual(len(links), 2)
        for link in links:
            self.assertEqual(set(link), {"label", "url"})
            self.assertTrue(link["label"])
            self.assertTrue(link["url"].startswith("https://"))
        self.assertEqual(scrapers.find_location(GASTONS)["menu_links"], [])

    def test_only_markets_are_24_hour(self):
        always_open = {e["key"] for e in scrapers.LOCATIONS if e["open_24_hours"]}
        self.assertEqual(always_open, {
            GASTONS, "daily-dose-self-service-market",
            "sidley-austin-cafe-self-service-market", "commerce-cafe-self-service-market",
        })


class LocationHoursTests(SimpleTestCase):
    def hours(self, key, day):
        return hours_for_day(listing()[key], day, scrapers.find_location(key)["open_24_hours"])

    def test_hours_only_brand(self):
        hours = self.hours(DEN, TUESDAY)
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(8, 0), time(23, 0)))
        self.assertFalse(hours["is_closed"])
        self.assertFalse(hours["is_24_hours"])

    def test_24_hour_market(self):
        hours = self.hours(GASTONS, TUESDAY)
        self.assertTrue(hours["is_24_hours"])
        self.assertFalse(hours["is_closed"])
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(0, 0), time(23, 59)))

    def test_24_hour_market_on_a_day_with_a_closing_time(self):
        hours = self.hours(GASTONS, FRIDAY)  # "Fr 00:00-20:00"
        self.assertFalse(hours["is_24_hours"])
        self.assertFalse(hours["is_closed"])
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(0, 0), time(20, 0)))

    def test_midnight_to_midnight_is_closed_elsewhere(self):
        # The same text for a location that is not a 24-hour one.
        hours = hours_for_day(listing()[GASTONS], TUESDAY)
        self.assertTrue(hours["is_closed"])
        self.assertFalse(hours["is_24_hours"])
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(0, 0), time(0, 0)))

    def test_closed_day_is_flagged(self):
        hours = self.hours(TORTILLA, date(2027, 1, 30))  # a Saturday
        self.assertTrue(hours["is_closed"])
        self.assertEqual(hours["periods"], {})

    def test_off_wins_over_leftover_hours(self):
        self.assertEqual(parse_opening_hours("Mo-Fr 08:00-14:00; Sa off; Sa 08:00-14:00"),
                         {d: (time(8, 0), time(14, 0)) for d in range(5)})
        self.assertTrue(self.hours(COMMERCE, date(2027, 1, 30))["is_closed"])

    def test_broken_schedules_never_raise(self):
        broken = [
            None, {}, {"aemAttributes": None}, {"aemAttributes": {"hoursOfOperation": "soon"}},
            {"aemAttributes": {"hoursOfOperation": {"schedule": "none"}}},
            {"aemAttributes": {"hoursOfOperation": {"schedule": [
                None, {"type": "standard", "meal_periods": [None, {"meal_period": 3, "opening_hours": 7}, "x"]},
            ]}}},
            {"aemAttributes": {"hoursOfOperation": {"schedule": [
                {"type": "standard", "meal_periods": {"meal_period": "All Day"}},
            ]}}},
        ]
        for value in broken:
            hours = hours_for_day(value, TUESDAY, True)
            self.assertTrue(hours["is_closed"], value)
            self.assertEqual(hours["periods"], {})


class NamesOnlyItemTests(SimpleTestCase):
    def test_items_without_nutrition_or_statement_have_unknown_allergens(self):
        menu = parse_menu(all_day_menu(COMMERCE), TERM_DAY)
        items = [item for _, station_items in menu["stations"] for item in station_items]
        self.assertEqual(len(items), 4)
        for item in items:
            self.assertEqual(item["allergens"], [UNKNOWN_ALLERGENS])
            self.assertTrue(all(value is None for value in item["nutrition"].values()))

    def test_items_with_nutrition_keep_their_empty_allergen_list(self):
        menu = parse_menu(all_day_menu(TORTILLA), TERM_DAY)
        items = [item for _, station_items in menu["stations"] for item in station_items]
        self.assertEqual(len(items), 4)
        for item in items:
            self.assertEqual(item["allergens"], [])
            self.assertIsNotNone(item["nutrition"]["calories"])


class LoadLocationTests(TestCase):
    def test_hours_only_brand(self):
        summary = load_location_hours(DEN, TUESDAY, listing()[DEN])
        self.assertEqual(summary["periods"], [])
        hall = DiningHall.objects.get(name=DEN)
        self.assertEqual((hall.url_key, hall.kind, hall.has_menu), (DEN, "brand", False))
        self.assertEqual(hall.display_name, "The Den")
        self.assertEqual(hall.address, "551 Brandon Avenue, Charlottesville, VA 22903")
        self.assertTrue(hall.description)
        self.assertEqual(len(hall.menu_links), 2)
        self.assertEqual(hall.scrape_url, "https://virginia.mydininghub.com/locations/the-den")
        day = Day.objects.get(dining_hall=hall)
        self.assertEqual((day.date, day.day_name), (TUESDAY, "Tuesday"))
        self.assertEqual((day.open_time, day.close_time), (time(8, 0), time(23, 0)))
        self.assertFalse(day.is_closed)
        self.assertFalse(day.is_24_hours)
        self.assertEqual(Period.objects.count(), 0)

    def test_24_hour_market(self):
        load_location_hours(GASTONS, TUESDAY, listing()[GASTONS])
        day = Day.objects.get(dining_hall__name=GASTONS)
        self.assertTrue(day.is_24_hours)
        self.assertFalse(day.is_closed)
        self.assertEqual(DiningHall.objects.get(name=GASTONS).kind, "market")

    def test_closed_day(self):
        load_location_hours(TORTILLA, date(2027, 1, 30), listing()[TORTILLA])
        day = Day.objects.get()
        self.assertTrue(day.is_closed)
        self.assertFalse(day.is_24_hours)
        self.assertEqual((day.open_time, day.close_time), (time(0, 0), time(0, 0)))

    def test_all_day_cafe_with_names_only_items(self):
        summary = load_hall_day(COMMERCE, TERM_DAY, location(COMMERCE), {ALL_DAY: all_day_menu(COMMERCE)})
        self.assertEqual(len(summary["periods"]), 1)
        period = Period.objects.get()
        self.assertEqual((period.name, period.vendor_id), ("All Day", "4"))
        self.assertEqual((period.start_time, period.end_time), (time(8, 0), time(14, 0)))
        self.assertEqual(
            sorted(Station.objects.values_list("name", flat=True)),
            ["Cavalier Bakery", "Made to Order Bagels"],
        )
        self.assertEqual(MenuItem.objects.count(), 4)
        for item in MenuItem.objects.all():
            self.assertEqual([a.name for a in item.allergens.all()], [UNKNOWN_ALLERGENS])
        # No nutrition was published: nothing is stored as zero.
        self.assertFalse(NutritionInfo.objects.exclude(calories__isnull=True).exists())
        toast = MenuItem.objects.get(item_name="Avocado Toast")
        self.assertTrue(toast.item_description.startswith("Everything Bagel"))
        hall = DiningHall.objects.get()
        self.assertEqual((hall.name, hall.kind, hall.has_menu), (COMMERCE, "cafe", True))

    def test_location_with_nutrition(self):
        load_hall_day(TORTILLA, TERM_DAY, location(TORTILLA), {ALL_DAY: all_day_menu(TORTILLA)})
        day = Day.objects.get()
        self.assertEqual((day.open_time, day.close_time), (time(11, 0), time(21, 0)))
        self.assertFalse(day.is_closed)
        self.assertEqual(sorted(Station.objects.values_list("name", flat=True)), ["Proteins", "Toppings & Salsas"])
        chicken = MenuItem.objects.get(item_name="Adobo Chicken")
        self.assertEqual(chicken.nutrition_info.calories, Decimal("260.00"))
        self.assertEqual(chicken.allergens.count(), 0)
        self.assertEqual(DiningHall.objects.get().kind, "counter")

    def test_url_key_of_a_hall_is_stored_under_its_short_name(self):
        load_location_hours("fresh-food-company", TUESDAY, listing()["fresh-food-company"])
        self.assertEqual(DiningHall.objects.get().name, "newcomb")

    def test_hours_only_load_keeps_the_stored_menu(self):
        load_hall_day(TORTILLA, TERM_DAY, location(TORTILLA), {ALL_DAY: all_day_menu(TORTILLA)})
        load_location_hours(TORTILLA, TERM_DAY, listing()[TORTILLA])
        self.assertEqual(Day.objects.count(), 1)
        self.assertEqual(Period.objects.count(), 1)
        self.assertEqual(MenuItem.objects.count(), 4)

    def test_unknown_location(self):
        with self.assertRaises(ValueError):
            load_location_hours("nowhere", TUESDAY, {})


class FakeSiteClient:
    """Stands in for DiningHubClient; answers from the fixtures."""

    broken = ()  # url keys whose getLocation request fails

    def __init__(self, **kwargs):
        self.request_count = 0
        self.calls = []

    def get_locations(self):
        self.request_count += 1
        self.calls.append(("getLocations",))
        return listing()

    def get_location(self, key):
        self.request_count += 1
        self.calls.append(("getLocation", key))
        if key in self.broken:
            raise scrapers.DiningHubError("getLocation: HTTP 500")
        if key in MENU_FIXTURES:
            return location(key)
        return listing()[key]  # hours, but no meal periods: nothing to fetch

    def get_products(self, skus):
        self.request_count += 1
        return []

    def get_location_recipes(self, key, day, meal_period_id):
        self.request_count += 1
        self.calls.append(("getLocationRecipes", key))
        if key in MENU_FIXTURES and day == TERM_DAY:
            return all_day_menu(key)
        return {"locationRecipesMap": None, "products": None}


class AllLocationsCommandTests(TestCase):
    def run_command(self, *args, client=FakeSiteClient):
        made = []

        def factory(**kwargs):
            made.append(client(**kwargs))
            return made[-1]

        out, err = StringIO(), StringIO()
        try:
            with mock.patch("api.management.commands.scrape_menus.DiningHubClient", factory):
                call_command("scrape_menus", *args, "--pause", "0", stdout=out, stderr=err)
        finally:
            self.output, self.errors, self.client_used = out.getvalue(), err.getvalue(), made[-1] if made else None
        return self.output

    def test_all_locations(self):
        output = self.run_command("--all-locations", "--date", "2027-01-26")
        self.assertEqual(DiningHall.objects.count(), 36)
        self.assertEqual(Day.objects.count(), 36)
        self.assertEqual(Day.objects.filter(is_24_hours=True).count(), 4)
        self.assertEqual(MenuItem.objects.count(), 8)
        self.assertEqual(Period.objects.count(), 2)
        self.assertIn("the-den 2027-01-26: open 08:00-23:00 (hours only)", output)
        self.assertIn("gaston-s-market 2027-01-26: open 24 hours (hours only)", output)
        self.assertIn("commerce-cafe 2027-01-26: open 08:00-14:00", output)
        calls = self.client_used.calls
        self.assertEqual(calls.count(("getLocations",)), 1)
        # Every location is asked for its details, to check for a menu.
        asked = [call[1] for call in calls if call[0] == "getLocation"]
        self.assertEqual(sorted(asked), sorted(e["url_key"] for e in scrapers.LOCATIONS))
        # Only the ones whose answer lists meal periods are asked for menus.
        self.assertEqual({call[1] for call in calls if call[0] == "getLocationRecipes"}, MENU_FIXTURES)

    def test_all_locations_twice_changes_nothing(self):
        self.run_command("--all-locations", "--date", "2027-01-26")
        ids = sorted(MenuItem.objects.values_list("id", flat=True))
        self.run_command("--all-locations", "--date", "2027-01-26")
        self.assertEqual(sorted(MenuItem.objects.values_list("id", flat=True)), ids)
        self.assertEqual(Day.objects.count(), 36)

    def test_hours_only(self):
        output = self.run_command("--all-locations", "--hours-only", "--date", "2026-12-15")
        self.assertEqual(Day.objects.count(), 36)
        self.assertEqual(MenuItem.objects.count(), 0)
        self.assertEqual(self.client_used.calls, [("getLocations",)])
        self.assertIn("Requests made: 1", output)
        self.assertTrue(Day.objects.get(dining_hall__name="newcomb").is_closed)
        self.assertFalse(Day.objects.get(dining_hall__name="ohill").is_closed)

    def test_one_location_by_url_key(self):
        output = self.run_command("--hall", TORTILLA, "--date", "2027-01-26")
        self.assertIn("twisted-tortilla-at-the-castle 2027-01-26: open 11:00-21:00", output)
        self.assertIn("All Day (11:00-21:00): 2 stations, 4 items", output)
        self.assertEqual(DiningHall.objects.count(), 1)

    def test_one_hours_only_location(self):
        output = self.run_command("--hall", DEN, "--date", "2026-12-15")
        self.assertIn("the-den 2026-12-15: open 08:00-23:00 (hours only)", output)
        self.assertEqual(self.client_used.calls, [("getLocation", DEN)])

    def test_unknown_location(self):
        with self.assertRaises(CommandError):
            self.run_command("--hall", "nowhere")

    def test_one_failing_location_does_not_stop_the_others(self):
        class Broken(FakeSiteClient):
            broken = (COMMERCE,)

        with self.assertRaises(CommandError):
            self.run_command("--all-locations", "--date", "2027-01-26", client=Broken)
        self.assertIn("failed: commerce-cafe", self.errors)
        self.assertEqual(Day.objects.count(), 36)  # its hours still came from the list
        self.assertEqual(MenuItem.objects.filter(station__period__day__dining_hall__name=TORTILLA).count(), 4)
        self.assertEqual(MenuItem.objects.filter(station__period__day__dining_hall__name=COMMERCE).count(), 0)


NEW_SPOT = "the-new-spot"


def with_menu_like_commerce(url_key, name=None):
    """A getLocation answer for ``url_key`` that lists Commerce Cafe's "All Day" menu."""
    answer = copy.deepcopy(location(COMMERCE))
    answer["commerceAttributes"]["url_key"] = url_key
    if name:
        answer["aemAttributes"]["name"] = name
        answer["aemAttributes"]["description"] = {"html": "<p>Fresh.</p>", "plaintext": "Fresh."}
        answer["commerceAttributes"].update({"address_line_1": "1 New Road", "address_line_2": None})
    return answer


def without_active_menus(key):
    answer = copy.deepcopy(location(key))
    answer["commerceAttributes"]["hasActiveMenus"] = False
    return answer


def without_meal_periods(key):
    answer = copy.deepcopy(location(key))
    answer["commerceAttributes"]["meal_periods"] = []
    return answer


class SiteChangesClient(FakeSiteClient):
    """FakeSiteClient with the site changed: other details, added or removed locations."""

    details = {}   # url key -> getLocation answer
    added = {}     # url key -> getLocations entry
    removed = ()   # url keys no longer listed

    def get_locations(self):
        found = super().get_locations()
        for key in self.removed:
            found.pop(key, None)
        found.update(copy.deepcopy(self.added))
        return found

    def get_location(self, key):
        if key in self.details and key not in self.broken:
            self.request_count += 1
            self.calls.append(("getLocation", key))
            return copy.deepcopy(self.details[key])
        return super().get_location(key)

    def get_location_recipes(self, key, day, meal_period_id):
        if key in self.details and day == TERM_DAY:
            self.request_count += 1
            self.calls.append(("getLocationRecipes", key))
            return all_day_menu(COMMERCE)
        return super().get_location_recipes(key, day, meal_period_id)


def site(**changes):
    return type("ChangedSite", (SiteChangesClient,), changes)


class SiteHasMenuTests(SimpleTestCase):
    def test_meal_periods_and_active_menus(self):
        self.assertTrue(site_has_menu(location(COMMERCE)))

    def test_meal_periods_without_active_menus(self):
        # Seen on the site between terms: periods listed, no menus published.
        # The location keeps its place on the Menu page.
        self.assertTrue(site_has_menu(without_active_menus(COMMERCE)))

    def test_active_menus_flag_missing(self):
        answer = location(COMMERCE)
        del answer["commerceAttributes"]["hasActiveMenus"]
        self.assertTrue(site_has_menu(answer))

    def test_no_meal_periods(self):
        self.assertFalse(site_has_menu(listing()[DEN]))
        self.assertFalse(site_has_menu({}))
        self.assertFalse(site_has_menu(None))


class MenuDetectionCommandTests(AllLocationsCommandTests.__base__):
    run_command = AllLocationsCommandTests.run_command

    def has_menu(self, key):
        return DiningHall.objects.get(name=key).has_menu

    def den_items(self):
        return MenuItem.objects.filter(station__period__day__dining_hall__name=DEN).count()

    def test_location_that_gains_a_menu(self):
        self.run_command("--all-locations", "--date", "2027-01-26")
        self.assertFalse(self.has_menu(DEN))
        output = self.run_command("--all-locations", "--date", "2027-01-26",
                                  client=site(details={DEN: with_menu_like_commerce(DEN)}))
        self.assertTrue(self.has_menu(DEN))
        self.assertEqual(self.den_items(), 4)
        self.assertIn("Gained a menu since the last load: the-den\n", output)
        self.assertIn("Lost its menu since the last load: none\n", output)
        differs = next(line for line in output.splitlines() if line.startswith("Different from the registry"))
        self.assertIn("the-den (menu)", differs)
        # Registry values that are human decisions stay.
        hall = DiningHall.objects.get(name=DEN)
        self.assertEqual((hall.kind, hall.display_name, len(hall.menu_links)), ("brand", "The Den", 2))

    def test_location_that_loses_its_menu(self):
        self.run_command("--all-locations", "--date", "2027-01-26")
        self.assertTrue(self.has_menu(COMMERCE))
        output = self.run_command("--all-locations", "--date", "2027-01-26",
                                  client=site(details={COMMERCE: without_meal_periods(COMMERCE)}))
        self.assertFalse(self.has_menu(COMMERCE))
        self.assertIn("Lost its menu since the last load: commerce-cafe\n", output)
        self.assertIn("commerce-cafe 2027-01-26: open 08:00-14:00 (hours only)", output)
        self.assertNotIn(("getLocationRecipes", COMMERCE), self.client_used.calls)

    def test_inactive_location_with_meal_periods_keeps_its_menu(self):
        self.run_command("--all-locations", "--date", "2027-01-26")
        output = self.run_command("--all-locations", "--date", "2027-01-26",
                                  client=site(details={COMMERCE: without_active_menus(COMMERCE)}))
        self.assertTrue(self.has_menu(COMMERCE))
        self.assertIn("Lost its menu since the last load: none\n", output)
        self.assertIn(("getLocationRecipes", COMMERCE), self.client_used.calls)

    def test_failed_check_keeps_the_stored_value(self):
        self.run_command("--all-locations", "--date", "2027-01-26",
                         client=site(details={DEN: with_menu_like_commerce(DEN)}))
        self.assertTrue(self.has_menu(DEN))
        with self.assertRaises(CommandError):
            self.run_command("--all-locations", "--date", "2027-01-27",
                             client=site(details={DEN: with_menu_like_commerce(DEN)}, broken=(DEN,)))
        self.assertIn("the-den: could not check for a menu", self.errors)
        self.assertTrue(self.has_menu(DEN))
        self.assertTrue(Day.objects.filter(dining_hall__name=DEN, date=date(2027, 1, 27)).exists())
        self.assertIn("Lost its menu since the last load: none\n", self.output)

    def test_failed_check_of_an_unstored_location_uses_the_registry(self):
        with self.assertRaises(CommandError):
            self.run_command("--all-locations", "--date", "2027-01-26", client=site(broken=(DEN, COMMERCE)))
        self.assertFalse(self.has_menu(DEN))
        self.assertTrue(self.has_menu(COMMERCE))

    def test_new_location(self):
        listed = copy.deepcopy(listing()[DEN])
        listed["commerceAttributes"]["url_key"] = NEW_SPOT
        listed["aemAttributes"]["name"] = "The New Spot"
        changed = site(added={NEW_SPOT: listed},
                       details={NEW_SPOT: with_menu_like_commerce(NEW_SPOT, "The New Spot")})
        output = self.run_command("--all-locations", "--date", "2027-01-26", client=changed)
        self.assertIn("New location on the dining site: the-new-spot (The New Spot)", output)
        self.assertIn("New locations: the-new-spot\n", output)
        self.assertEqual(DiningHall.objects.count(), 37)
        hall = DiningHall.objects.get(name=NEW_SPOT)
        self.assertEqual(
            (hall.url_key, hall.display_name, hall.kind, hall.has_menu, hall.menu_links),
            (NEW_SPOT, "The New Spot", "other", True, []),
        )
        self.assertEqual(hall.address, "1 New Road, Charlottesville, VA 22903")
        self.assertEqual(hall.description, "Fresh.")
        self.assertEqual(hall.scrape_url, "https://virginia.mydininghub.com/locations/the-new-spot")
        self.assertEqual(MenuItem.objects.filter(station__period__day__dining_hall=hall).count(), 4)
        # A second load finds nothing new and changes nothing.
        ids = sorted(MenuItem.objects.values_list("id", flat=True))
        output = self.run_command("--all-locations", "--date", "2027-01-26", client=changed)
        self.assertIn("New locations: the-new-spot\n", output)
        self.assertEqual(DiningHall.objects.count(), 37)
        self.assertEqual(sorted(MenuItem.objects.values_list("id", flat=True)), ids)
        # It can be loaded on its own by its key.
        self.run_command("--hall", NEW_SPOT, "--date", "2027-01-26", client=changed)
        self.assertEqual(self.client_used.calls[0], ("getLocation", NEW_SPOT))

    def test_location_that_leaves_the_site(self):
        self.run_command("--all-locations", "--date", "2027-01-26")
        output = self.run_command("--all-locations", "--date", "2027-01-27", client=site(removed=(DEN,)))
        self.assertIn("Missing from the site (rows kept): the-den\n", output)
        self.assertIn("the-den: no longer in the site's list of locations; its row is kept", output)
        self.assertEqual(DiningHall.objects.count(), 36)
        self.assertTrue(Day.objects.filter(dining_hall__name=DEN, date=TERM_DAY).exists())
        self.assertFalse(Day.objects.filter(dining_hall__name=DEN, date=date(2027, 1, 27)).exists())
        self.assertNotIn(("getLocation", DEN), self.client_used.calls)

    def test_hours_only_makes_no_check(self):
        self.run_command("--all-locations", "--date", "2027-01-26",
                         client=site(details={DEN: with_menu_like_commerce(DEN)}))
        output = self.run_command("--all-locations", "--hours-only", "--date", "2027-01-27",
                                  client=site(details={COMMERCE: without_meal_periods(COMMERCE)}))
        self.assertEqual(self.client_used.calls, [("getLocations",)])
        self.assertIn("Requests made: 1", output)
        self.assertTrue(self.has_menu(DEN))       # stored values stay
        self.assertTrue(self.has_menu(COMMERCE))
        self.assertIn("Menu check: 0 location(s) checked", output)


class SchedulerTests(SimpleTestCase):
    def test_daily_job_loads_every_location(self):
        from config import scheduler

        with mock.patch.object(scheduler, "call_command") as command:
            scheduler.scrape_menus_job()
        command.assert_called_once_with("scrape_menus", all_locations=True)
