from datetime import date, datetime, time
from unittest import mock
from zoneinfo import ZoneInfo

from django.test import TestCase

from api.models import (
    Allergen,
    Day,
    DiningHall,
    MenuItem,
    NutritionInfo,
    Period,
    Station,
)

CAMPUS = ZoneInfo("America/New_York")
TODAY = date(2026, 12, 18)


def campus_time(hour, minute=0):
    return datetime(2026, 12, 18, hour, minute, tzinfo=CAMPUS)


def make_location(key, **fields):
    fields.setdefault("display_name", key.title())
    fields.setdefault("url_key", key)
    return DiningHall.objects.create(
        name=key, scrape_url="https://example.com/" + key, **fields
    )


def make_day(location, open_time=time(11, 0), close_time=time(20, 0), on=TODAY, **fields):
    return Day.objects.create(
        dining_hall=location,
        date=on,
        day_name=on.strftime("%A"),
        open_time=open_time,
        close_time=close_time,
        **fields,
    )


def make_period(day, name="Lunch", start=time(11, 0), end=time(14, 0)):
    return Period.objects.create(
        day=day, name=name, vendor_id="1", start_time=start, end_time=end
    )


def make_item(period, name="Soup", station="Main"):
    station_row, _ = Station.objects.get_or_create(
        period=period, name=station, defaults={"number": "1"}
    )
    return MenuItem.objects.create(station=station_row, item_name=name)


class ViewTestCase(TestCase):
    """Pins the campus clock so the tests do not depend on when they run."""

    now = campus_time(12, 0)

    def setUp(self):
        patcher = mock.patch("api.views._campus_now", side_effect=lambda: self.now)
        patcher.start()
        self.addCleanup(patcher.stop)

    def locations(self, query=""):
        response = self.client.get("/api/locations/" + query)
        self.assertEqual(response.status_code, 200)
        return response.json()

    def location(self, key, query=""):
        for entry in self.locations(query)["locations"]:
            if entry["key"] == key:
                return entry
        self.fail(f"{key} is not in the locations response")


class LocationsShapeTests(ViewTestCase):
    def test_full_entry_shape(self):
        launch = make_location(
            "launch-kitchen",
            display_name="Launch Kitchen",
            kind="counter",
            address="551 Brandon Ave",
            description="Rotating concepts.",
            has_menu=True,
            menu_links=[{"label": "Menu", "url": "https://example.com/menu.pdf"}],
        )
        day = make_day(launch)
        lunch = make_period(day)
        make_item(lunch)
        make_period(day, name="Late Night", start=time(18, 0), end=time(20, 0))

        data = self.locations()

        self.assertEqual(data, {
            "date": "2026-12-18",
            "locations": [{
                "key": "launch-kitchen",
                "name": "Launch Kitchen",
                "kind": "counter",
                "address": "551 Brandon Ave",
                "description": "Rotating concepts.",
                "has_menu": True,
                "menu_links": [{"label": "Menu", "url": "https://example.com/menu.pdf"}],
                "today": {
                    "loaded": True,
                    "is_closed": False,
                    "is_24_hours": False,
                    "open_time": "11:00:00",
                    "close_time": "20:00:00",
                    "periods": [
                        {"key": "lunch", "name": "Lunch", "start_time": "11:00:00",
                         "end_time": "14:00:00", "has_items": True},
                        {"key": "late_night", "name": "Late Night", "start_time": "18:00:00",
                         "end_time": "20:00:00", "has_items": False},
                    ],
                },
                "is_open_now": True,
            }],
        })

    def test_name_falls_back_to_the_key(self):
        make_location("the-den", display_name="")
        self.assertEqual(self.location("the-den")["name"], "the-den")

    def test_no_auth_needed(self):
        self.assertEqual(self.client.get("/api/locations/").status_code, 200)

    def test_every_location_listed_even_without_a_day(self):
        make_location("ohill", kind="dining_hall")
        make_location("the-den", kind="cafe")
        keys = [entry["key"] for entry in self.locations()["locations"]]
        self.assertEqual(keys, ["ohill", "the-den"])


class LocationsOrderingTests(ViewTestCase):
    def test_ordered_by_kind_then_sort_order_then_name(self):
        make_location("zz-other", kind="other")
        make_location("truck", kind="food_truck")
        make_location("store", kind="convenience")
        make_location("market", kind="market")
        make_location("brand", kind="brand")
        make_location("counter-b", kind="counter", display_name="Beta", sort_order=2)
        make_location("counter-z", kind="counter", display_name="Zeta", sort_order=1)
        make_location("counter-a", kind="counter", display_name="Alpha", sort_order=2)
        make_location("cafe", kind="cafe")
        make_location("runk", kind="dining_hall", sort_order=3)
        make_location("ohill", kind="dining_hall", sort_order=1)
        make_location("newcomb", kind="dining_hall", sort_order=2)

        keys = [entry["key"] for entry in self.locations()["locations"]]

        self.assertEqual(keys, [
            "ohill", "newcomb", "runk",
            "cafe",
            "counter-z", "counter-a", "counter-b",
            "brand", "market", "store", "truck", "zz-other",
        ])

    def test_periods_ordered_by_start_time(self):
        day = make_day(make_location("ohill"))
        make_period(day, name="Dinner", start=time(17, 0), end=time(20, 0))
        make_period(day, name="Breakfast", start=time(7, 0), end=time(10, 0))
        names = [p["name"] for p in self.location("ohill")["today"]["periods"]]
        self.assertEqual(names, ["Breakfast", "Dinner"])


class OpenNowTests(ViewTestCase):
    def open_now_at(self, hour, minute=0, **day_fields):
        DiningHall.objects.all().delete()
        make_day(make_location("spot"), **day_fields)
        self.now = campus_time(hour, minute)
        return self.location("spot")["is_open_now"]

    def test_open_between_open_and_close(self):
        self.assertIs(self.open_now_at(12), True)
        self.assertIs(self.open_now_at(11, 0), True)

    def test_closed_outside_the_hours(self):
        self.assertIs(self.open_now_at(10, 59), False)
        self.assertIs(self.open_now_at(20, 0), False)
        self.assertIs(self.open_now_at(23), False)

    def test_closed_day_is_never_open(self):
        closed = dict(open_time=time(0, 0), close_time=time(0, 0), is_closed=True)
        self.assertIs(self.open_now_at(0, 0, **closed), False)
        self.assertIs(self.open_now_at(12, **closed), False)
        entry = self.location("spot")
        self.assertIs(entry["today"]["loaded"], True)
        self.assertIs(entry["today"]["is_closed"], True)
        self.assertEqual(entry["today"]["open_time"], "00:00:00")

    def test_24_hours_is_always_open(self):
        all_day = dict(open_time=time(0, 0), close_time=time(0, 0), is_24_hours=True)
        self.assertIs(self.open_now_at(3, **all_day), True)
        self.assertIs(self.open_now_at(23, 59, **all_day), True)
        self.assertIs(self.location("spot")["today"]["is_24_hours"], True)

    def test_close_after_midnight(self):
        late = dict(open_time=time(17, 0), close_time=time(2, 0))
        self.assertIs(self.open_now_at(23, **late), True)
        self.assertIs(self.open_now_at(1, 30, **late), True)
        self.assertIs(self.open_now_at(2, 0, **late), False)
        self.assertIs(self.open_now_at(12, **late), False)
        self.assertIs(self.open_now_at(17, 0, **late), True)

    def test_not_loaded_when_no_day_row(self):
        make_location("spot")
        entry = self.location("spot")
        self.assertEqual(entry["today"], {
            "loaded": False,
            "is_closed": None,
            "is_24_hours": None,
            "open_time": None,
            "close_time": None,
            "periods": [],
        })
        self.assertIsNone(entry["is_open_now"])

    def test_a_day_row_for_another_date_does_not_count(self):
        make_day(make_location("spot"), on=date(2026, 12, 17))
        entry = self.location("spot")
        self.assertIs(entry["today"]["loaded"], False)
        self.assertIsNone(entry["is_open_now"])


class LocationsDateTests(ViewTestCase):
    def test_another_date_has_no_open_now(self):
        spot = make_location("spot")
        make_day(spot)
        make_day(spot, open_time=time(9, 0), close_time=time(15, 0), on=date(2026, 12, 19))

        data = self.locations("?date=2026-12-19")

        self.assertEqual(data["date"], "2026-12-19")
        entry = data["locations"][0]
        self.assertIs(entry["today"]["loaded"], True)
        self.assertEqual(entry["today"]["open_time"], "09:00:00")
        self.assertIsNone(entry["is_open_now"])

    def test_todays_date_given_explicitly_keeps_open_now(self):
        make_day(make_location("spot"))
        self.assertIs(self.location("spot", "?date=2026-12-18")["is_open_now"], True)

    def test_bad_date_is_a_400(self):
        response = self.client.get("/api/locations/?date=tomorrow")
        self.assertEqual(response.status_code, 400)
        self.assertIn("YYYY-MM-DD", response.json()["error"])


class LocationsQueryCountTests(ViewTestCase):
    def test_query_count_does_not_grow_with_locations(self):
        for index in range(12):
            day = make_day(make_location(f"spot-{index}"))
            for name in ("Breakfast", "Lunch", "Dinner"):
                make_item(make_period(day, name=name))

        with self.assertNumQueries(3):
            data = self.client.get("/api/locations/").json()

        self.assertEqual(len(data["locations"]), 12)


class AnyKeyMenuTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        self.kitchen = make_location("launch-kitchen", kind="counter")
        self.day = make_day(self.kitchen)
        self.lunch = make_period(self.day)

    def test_available_periods_for_a_non_hall_key(self):
        response = self.client.get("/api/available_periods/?hall=launch-kitchen")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {
            "dining_hall": "launch-kitchen",
            "date": "2026-12-18",
            "periods": [{"key": "lunch", "name": "Lunch"}],
        })

    def test_menu_info_for_a_non_hall_key(self):
        make_item(self.lunch, name="Grain Bowl")
        response = self.client.get("/api/menu_info/?hall=launch-kitchen&period=lunch")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data["dining_hall"], "launch-kitchen")
        self.assertEqual(data["date"], "2026-12-18")
        self.assertEqual(data["day_name"], "Friday")
        self.assertEqual(
            data["hall_hours"], {"open_time": "11:00:00", "close_time": "20:00:00"}
        )
        self.assertEqual(
            sorted(data["period"]),
            ["end_time", "id", "name", "start_time", "stations", "vendor_id"],
        )
        station = data["period"]["stations"][0]
        self.assertEqual(sorted(station), ["id", "menu_items", "name", "number"])
        self.assertEqual(station["menu_items"][0]["item_name"], "Grain Bowl")

    def test_hall_key_still_works(self):
        day = make_day(make_location("ohill", kind="dining_hall"))
        make_period(day, name="Breakfast", start=time(7, 0), end=time(10, 0))
        response = self.client.get("/api/available_periods/?hall=ohill")
        self.assertEqual(response.json(), {
            "dining_hall": "ohill",
            "date": "2026-12-18",
            "periods": [{"key": "breakfast", "name": "Breakfast"}],
        })

    def test_unknown_key_is_a_404(self):
        for url in (
            "/api/available_periods/?hall=nowhere",
            "/api/menu_info/?hall=nowhere&period=lunch",
        ):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 404, url)
            self.assertIn("nowhere", response.json()["error"])

    def test_missing_hall_is_a_400(self):
        self.assertEqual(self.client.get("/api/available_periods/").status_code, 400)
        self.assertEqual(self.client.get("/api/menu_info/?period=lunch").status_code, 400)

    def test_day_without_periods_gives_an_empty_list(self):
        make_day(make_location("the-den", kind="cafe"))
        response = self.client.get("/api/available_periods/?hall=the-den")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["periods"], [])

    def test_no_day_row_is_a_404(self):
        make_location("the-den", kind="cafe")
        response = self.client.get("/api/available_periods/?hall=the-den")
        self.assertEqual(response.status_code, 404)
        self.assertIn("could not be loaded for today", response.json()["error"])

    def test_date_parameter_picks_another_day(self):
        tomorrow = make_day(self.kitchen, on=date(2026, 12, 19))
        dinner = make_period(tomorrow, name="Dinner", start=time(17, 0), end=time(20, 0))
        make_item(dinner, name="Curry")

        periods = self.client.get(
            "/api/available_periods/?hall=launch-kitchen&date=2026-12-19"
        ).json()
        self.assertEqual(periods["date"], "2026-12-19")
        self.assertEqual(periods["periods"], [{"key": "dinner", "name": "Dinner"}])

        menu = self.client.get(
            "/api/menu_info/?hall=launch-kitchen&period=dinner&date=2026-12-19"
        ).json()
        self.assertEqual(menu["date"], "2026-12-19")
        self.assertEqual(menu["day_name"], "Saturday")
        self.assertEqual(
            menu["period"]["stations"][0]["menu_items"][0]["item_name"], "Curry"
        )

    def test_bad_date_is_a_400(self):
        for url in (
            "/api/available_periods/?hall=launch-kitchen&date=12/19/2026",
            "/api/menu_info/?hall=launch-kitchen&period=lunch&date=12/19/2026",
        ):
            self.assertEqual(self.client.get(url).status_code, 400, url)

    def test_menu_query_count_does_not_grow_with_items(self):
        for index in range(15):
            item = make_item(self.lunch, name=f"Item {index}", station=f"Station {index % 3}")
            NutritionInfo.objects.create(menu_item=item, calories=100)
        with self.assertNumQueries(8):
            response = self.client.get("/api/menu_info/?hall=launch-kitchen&period=lunch")
        self.assertEqual(response.status_code, 200)


class ItemNutritionTests(ViewTestCase):
    def setUp(self):
        super().setUp()
        day = make_day(make_location("the-den", kind="cafe"))
        self.lunch = make_period(day)

    def items(self):
        data = self.client.get("/api/menu_info/?hall=the-den&period=lunch").json()
        return {
            item["item_name"]: item
            for station in data["period"]["stations"]
            for item in station["menu_items"]
        }

    def test_names_only_item(self):
        item = make_item(self.lunch, name="Daily Special")
        item.allergens.add(Allergen.objects.create(name="Information Not Available"))

        out = self.items()["Daily Special"]

        self.assertIs(out["has_nutrition"], False)
        # As before this change, an item with no nutrition row has a null nutrition_info.
        self.assertIsNone(out["nutrition_info"])
        self.assertEqual(out["allergens"], [{"name": "Information Not Available"}])
        for field in (
            "id", "item_name", "item_description", "ingredients", "item_category",
            "is_gluten", "is_vegan", "is_vegetarian", "allergens",
        ):
            self.assertIn(field, out)

    def test_nutrition_row_without_calories_is_not_nutrition(self):
        item = make_item(self.lunch, name="Mystery")
        NutritionInfo.objects.create(menu_item=item, calories=None)
        self.assertIs(self.items()["Mystery"]["has_nutrition"], False)

    def test_item_with_calories_has_nutrition(self):
        item = make_item(self.lunch, name="Oatmeal")
        NutritionInfo.objects.create(menu_item=item, calories=150, serving_size="1 cup")

        out = self.items()["Oatmeal"]

        self.assertIs(out["has_nutrition"], True)
        self.assertEqual(out["nutrition_info"]["calories"], "150.00")
        self.assertEqual(out["nutrition_info"]["serving_size"], "1 cup")
