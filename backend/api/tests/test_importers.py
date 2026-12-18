"""Offline tests for the dining site importer.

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
from api.hours import hours_for_day, parse_opening_hours, pick_schedule
from api.importers import id_list, load_hall_day, parse_menu, parse_product, pick_variant
from api.models import Allergen, Day, DiningHall, MenuItem, NutritionInfo, Period, Station

FIXTURES = Path(__file__).parent / "fixtures" / "dininghub"
DAY = date(2026, 12, 18)  # a Friday, inside the special schedule "12/12 - 12/18"
LUNCH = 25
MISSING_SKU = "217918_100536_M14856_1"  # listed for a station, absent from products


def fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def location():
    return fixture("getLocation-ohill.json")["data"]["getLocation"]


def lunch():
    return fixture("recipes-ohill-2026-12-18-lunch.json")["data"]["getLocationRecipes"]


def null_menu():
    return fixture("recipes-null.json")["data"]["getLocationRecipes"]


def variant_products():
    """Answer of the product query for the serving sizes of two toppings."""
    return fixture("products-variants.json")["data"]["Catalog_products"]


def lunch_with_variants():
    menu = lunch()
    menu["variantProducts"] = variant_products()
    return menu


def serving_variant(serving, calories, sku="v"):
    return {"sku": sku, "name": "Thing", "attributes": [
        {"name": "serving_combined", "value": serving},
        {"name": "calories", "value": calories},
    ]}


def product(name):
    return next(p for p in lunch()["products"]["items"] if p["name"] == name)


def attribute(prod, name):
    return next(a["value"] for a in prod["attributes"] if a["name"] == name)


class IdListTests(SimpleTestCase):
    def test_single_value_is_a_string(self):
        self.assertEqual(id_list("78"), ["78"])

    def test_several_values_are_a_list(self):
        self.assertEqual(id_list(["63", "57"]), ["63", "57"])

    def test_zero_and_empty_mean_none(self):
        for value in ("0", "", None, [], ["0"]):
            self.assertEqual(id_list(value), [], value)


class ParseProductTests(SimpleTestCase):
    def test_tags_as_single_string(self):
        raw = product("Turkey Burger Patty")
        self.assertEqual(attribute(raw, "recipe_attributes"), "78")  # not a list
        parsed = parse_product(raw)
        self.assertFalse(parsed["is_gluten"])
        self.assertFalse(parsed["is_vegan"])
        self.assertFalse(parsed["is_vegetarian"])

    def test_allergens_as_single_string(self):
        raw = product("Blue Cheese Dressing")
        self.assertEqual(attribute(raw, "allergens_intolerances"), "45")
        parsed = parse_product(raw)
        self.assertEqual(parsed["allergens"], ["Milk"])
        self.assertTrue(parsed["is_vegetarian"])
        self.assertFalse(parsed["is_vegan"])

    def test_allergens_as_list(self):
        parsed = parse_product(product("Crispy Chicken Nuggets"))
        self.assertEqual(parsed["allergens"], ["Wheat", "Soy"])

    def test_zero_means_no_allergens(self):
        raw = product("BBQ Spiced Shredded Chicken")
        self.assertEqual(attribute(raw, "allergens_intolerances"), "0")
        self.assertEqual(parse_product(raw)["allergens"], [])

    def test_empty_tags_mean_no_flags(self):
        raw = product("Crispy Chicken Nuggets")
        self.assertEqual(attribute(raw, "recipe_attributes"), "")
        parsed = parse_product(raw)
        self.assertTrue(parsed["is_gluten"])  # not tagged "Made Without Gluten"
        self.assertFalse(parsed["is_vegan"])
        self.assertFalse(parsed["is_vegetarian"])

    def test_vegan_item(self):
        parsed = parse_product(product("Roasted Red Potatoes"))
        self.assertTrue(parsed["is_vegan"])
        self.assertTrue(parsed["is_vegetarian"])
        self.assertFalse(parsed["is_gluten"])

    def test_incomplete_allergen_information(self):
        parsed = parse_product(product("Burger Sauce"))
        self.assertEqual(
            parsed["allergens"], ["Soy", "Eggs", "Fish", "Information Not Available"]
        )

    def test_allergens_from_statement_when_ids_are_absent(self):
        parsed = parse_product({
            "sku": "x",
            "name": "Toast",
            "attributes": [{"name": "allergen_statement", "value": "Contains: Wheat, Tree Nuts"}],
        })
        self.assertEqual(parsed["allergens"], ["Wheat", "Tree Nuts"])

    def test_nutrition_and_text(self):
        parsed = parse_product(product("BBQ Spiced Shredded Chicken"))
        self.assertEqual(parsed["name"], "BBQ Spiced Shredded Chicken")
        self.assertEqual(parsed["serving_size"], "3 ozw")
        self.assertTrue(parsed["ingredients"].startswith("Chicken Thigh"))
        self.assertIn("BBQ spices", parsed["description"])
        self.assertEqual(parsed["nutrition"]["calories"], Decimal("110.55"))
        self.assertEqual(parsed["nutrition"]["total_sugars"], Decimal("0.39"))
        self.assertEqual(parsed["nutrition"]["sodium"], Decimal("405.89"))

    def test_marketing_name_wins_over_product_name(self):
        raw = product("O'Hill Smash Burger*")
        self.assertEqual(parse_product(raw)["name"], "O'Hill Smash Burger")


class ParseMenuTests(SimpleTestCase):
    def test_normal_menu(self):
        menu = parse_menu(lunch(), DAY)
        self.assertEqual(
            [(number, len(items)) for number, items in menu["stations"]],
            [("227475", 3), ("227484", 13), ("283510", 3)],
        )

    def test_sku_without_product_is_skipped_and_counted(self):
        raw = lunch()
        listed = [
            c["sku"]
            for s in raw["locationRecipesMap"]["dateSkuMap"][0]["stations"]
            for c in s["skus"]["configurable"]
        ]
        self.assertIn(MISSING_SKU, listed)
        self.assertNotIn(MISSING_SKU, [p["sku"] for p in raw["products"]["items"]])
        self.assertEqual(parse_menu(raw, DAY)["missing"], 1)

    def test_null_menu(self):
        self.assertEqual(parse_menu(null_menu(), DAY), {"stations": [], "missing": 0})
        self.assertEqual(parse_menu({}, DAY), {"stations": [], "missing": 0})
        self.assertEqual(parse_menu(None, DAY), {"stations": [], "missing": 0})

    def test_other_date_has_no_stations(self):
        self.assertEqual(parse_menu(lunch(), date(2026, 12, 17))["stations"], [])

    def test_items_follow_the_menu_position(self):
        items = dict(parse_menu(lunch(), DAY)["stations"])["227484"]
        self.assertEqual(items[0]["name"], "Crispy Chicken Nuggets")
        self.assertEqual([i["position"] for i in items], sorted(i["position"] for i in items))


class VariantTests(SimpleTestCase):
    def chosen(self, *variants):
        picked = pick_variant([serving_variant(s, c) for s, c in variants])
        return attribute(picked, "serving_combined")

    def test_portion_is_preferred_to_reference_weights(self):
        self.assertEqual(
            self.chosen(("1/4 cup", "91.7"), ("1 pound", "733.2"), ("1 ozw", "45.8")), "1/4 cup"
        )

    def test_batch_sizes_are_set_aside(self):
        self.assertEqual(self.chosen(("1 sheet", "9000"), ("1 serving", "300")), "1 serving")

    def test_only_reference_weights(self):
        self.assertEqual(self.chosen(("1 pound", "733.2"), ("1 ozw", "45.8")), "1 ozw")

    def test_single_and_no_variant(self):
        self.assertEqual(self.chosen(("1 pound", "733.2")), "1 pound")
        self.assertIsNone(pick_variant([]))

    def test_configurable_product_takes_nutrition_from_its_variant(self):
        items = {i["name"]: i for i in dict(parse_menu(lunch_with_variants(), DAY)["stations"])["227484"]}
        onions = items["Caramelized Onions"]
        self.assertEqual(onions["serving_size"], "1/4 cup")
        self.assertEqual(onions["nutrition"]["calories"], Decimal("91.74"))
        self.assertEqual(onions["nutrition"]["total_sugars"], Decimal("3.25"))
        self.assertTrue(onions["is_vegan"])
        self.assertFalse(onions["is_gluten"])
        red = items["Sliced Red Onions"]
        self.assertEqual(red["serving_size"], "2 tablespoon")
        self.assertEqual(red["nutrition"]["calories"], Decimal("5.65"))
        # No variant was fetched for this one: it stays without nutrition.
        self.assertIsNone(items["Sliced Tomatoes"]["nutrition"]["calories"])

    def test_variant_stands_in_for_a_missing_parent(self):
        menu = lunch()
        configurable = [
            c
            for s in menu["locationRecipesMap"]["dateSkuMap"][0]["stations"]
            for c in s["skus"]["configurable"]
            if c["sku"] == MISSING_SKU
        ][0]
        variant = serving_variant("1 slice", "50", sku=configurable["variants"][0])
        variant["name"] = "Cheddar Cheese"
        menu["variantProducts"] = [variant]
        parsed = parse_menu(menu, DAY)
        self.assertEqual(parsed["missing"], 0)
        names = [i["name"] for i in dict(parsed["stations"])["227484"]]
        self.assertIn("Cheddar Cheese", names)

    def test_variant_skus(self):
        skus = scrapers.variant_skus(lunch(), DAY)
        self.assertIn("217918_100536_M9920_1_236349", skus)
        self.assertEqual(len(skus), len(set(skus)))
        self.assertEqual(scrapers.variant_skus(null_menu(), DAY), [])
        self.assertEqual(scrapers.variant_skus(lunch(), date(2026, 12, 17)), [])


class HoursTests(SimpleTestCase):
    def test_ranges_of_days(self):
        hours = parse_opening_hours("Mo-Fr 07:00-10:30; Sa-Su 08:00-10:30")
        self.assertEqual(hours[0], (time(7, 0), time(10, 30)))
        self.assertEqual(hours[4], (time(7, 0), time(10, 30)))
        self.assertEqual(hours[5], (time(8, 0), time(10, 30)))
        self.assertEqual(hours[6], (time(8, 0), time(10, 30)))

    def test_off_days_are_left_out(self):
        hours = parse_opening_hours("Mo-Th 08:30-20:00; Fr 08:30-14:15; Sa off; Su 10:00-20:00")
        self.assertEqual(sorted(hours), [0, 1, 2, 3, 4, 6])
        self.assertEqual(hours[4], (time(8, 30), time(14, 15)))

    def test_empty_and_unreadable_text(self):
        self.assertEqual(parse_opening_hours(""), {})
        self.assertEqual(parse_opening_hours(None), {})
        self.assertEqual(parse_opening_hours("by appointment"), {})
        self.assertEqual(parse_opening_hours("Mo-Su off"), {})

    def test_standard_schedule(self):
        monday = date(2026, 12, 7)
        schedules = location()["aemAttributes"]["hoursOfOperation"]["schedule"]
        self.assertEqual(pick_schedule(schedules, monday)["type"], "standard")
        hours = hours_for_day(location(), monday)
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(7, 0), time(23, 0)))
        self.assertEqual(hours["periods"]["Breakfast"], (time(7, 0), time(10, 30)))
        self.assertEqual(hours["periods"]["Evening Snack"], (time(20, 40), time(23, 0)))

    def test_special_schedule_replaces_the_standard_one(self):
        hours = hours_for_day(location(), DAY)
        self.assertEqual(hours["schedule"].strip(), "12/12 - 12/18")
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(7, 0), time(20, 0)))
        self.assertEqual(hours["periods"]["Lunch"], (time(11, 0), time(14, 0)))
        self.assertNotIn("Evening Snack", hours["periods"])  # not served that Friday

    def test_closed_day(self):
        hours = hours_for_day(location(), date(2026, 12, 25))
        self.assertEqual((hours["open_time"], hours["close_time"]), (time(0, 0), time(0, 0)))
        self.assertEqual(hours["periods"], {})

    def test_no_schedule_at_all(self):
        hours = hours_for_day({}, DAY)
        self.assertEqual(hours["periods"], {})
        self.assertEqual(hours["open_time"], time(0, 0))


class LoadHallDayTests(TestCase):
    def load(self, menus=None):
        if menus is None:
            menus = {10: null_menu(), LUNCH: lunch(), 16: null_menu(), 22: null_menu()}
        return load_hall_day("ohill", DAY, location(), menus)

    def test_normal_menu(self):
        summary = self.load()

        hall = DiningHall.objects.get()
        self.assertEqual(hall.name, "ohill")
        day = Day.objects.get()
        self.assertEqual((day.dining_hall, day.date, day.day_name), (hall, DAY, "Friday"))
        self.assertEqual((day.open_time, day.close_time), (time(7, 0), time(20, 0)))

        period = Period.objects.get()
        self.assertEqual((period.name, period.vendor_id), ("Lunch", "25"))
        self.assertEqual((period.start_time, period.end_time), (time(11, 0), time(14, 0)))

        stations = {s.name: s for s in Station.objects.all()}
        self.assertEqual(sorted(stations), ["Desserts", "True Balance", "Under the Hood"])
        self.assertEqual(stations["True Balance"].number, "227475")
        self.assertEqual(stations["True Balance"].menu_items.count(), 3)
        self.assertEqual(stations["Under the Hood"].menu_items.count(), 13)
        self.assertEqual(stations["Desserts"].menu_items.count(), 3)

        self.assertEqual(summary["periods"][0]["stations"], 3)
        self.assertEqual(summary["periods"][0]["items"], 19)
        self.assertEqual(summary["periods"][0]["missing"], 1)
        self.assertEqual(summary["empty"], ["Breakfast", "Dinner", "Evening Snack"])

    def test_item_fields(self):
        self.load()
        chicken = MenuItem.objects.get(item_name="BBQ Spiced Shredded Chicken")
        self.assertEqual(chicken.station.name, "True Balance")
        self.assertIn("BBQ spices", chicken.item_description)
        self.assertTrue(chicken.ingredients.startswith("Chicken Thigh"))
        self.assertFalse(chicken.is_gluten)
        self.assertFalse(chicken.is_vegan)
        self.assertEqual(chicken.allergens.count(), 0)
        nutrition = chicken.nutrition_info
        self.assertEqual(nutrition.calories, Decimal("110.55"))
        self.assertEqual(nutrition.protein, Decimal("15.98"))
        self.assertEqual(nutrition.total_fat, Decimal("4.50"))
        self.assertEqual(nutrition.total_sugars, Decimal("0.39"))
        self.assertEqual(nutrition.serving_size, "3 ozw")

        cupcake = MenuItem.objects.get(item_name="Lemon Cupcake")
        self.assertEqual(
            sorted(a.name for a in cupcake.allergens.all()), ["Eggs", "Milk", "Soy", "Wheat"]
        )
        self.assertTrue(cupcake.is_vegetarian)
        self.assertFalse(cupcake.is_vegan)
        self.assertTrue(cupcake.is_gluten)

    def test_configurable_product(self):
        self.load()
        raw = product("Fontana Strawberry Cheesecake Blondie")
        self.assertEqual(raw["__typename"], "Catalog_ComplexProductView")
        blondie = MenuItem.objects.get(item_name="Fontana Strawberry Cheesecake Blondie")
        self.assertEqual(blondie.station.name, "Desserts")
        self.assertEqual(
            [a.name for a in blondie.allergens.all()], ["Information Not Available"]
        )
        # The site sends no nutrition for these; the row exists with empty values.
        self.assertIsNone(blondie.nutrition_info.calories)
        self.assertIsNone(blondie.nutrition_info.serving_size)

    def test_configurable_product_with_variants(self):
        self.load({LUNCH: lunch_with_variants()})
        onions = MenuItem.objects.get(item_name="Caramelized Onions")
        self.assertEqual(onions.nutrition_info.serving_size, "1/4 cup")
        self.assertEqual(onions.nutrition_info.calories, Decimal("91.74"))
        self.assertEqual(MenuItem.objects.count(), 19)

    def test_null_menu(self):
        summary = self.load({10: null_menu(), LUNCH: null_menu(), 16: null_menu(), 22: null_menu()})
        self.assertEqual(Day.objects.count(), 1)
        self.assertEqual(Period.objects.count(), 0)
        self.assertEqual(MenuItem.objects.count(), 0)
        self.assertEqual(summary["periods"], [])
        self.assertEqual(len(summary["empty"]), 4)

    def test_loading_twice_changes_nothing(self):
        self.load()
        counts = [m.objects.count() for m in (DiningHall, Day, Period, Station, MenuItem, NutritionInfo, Allergen)]
        item_ids = sorted(MenuItem.objects.values_list("id", flat=True))
        self.assertEqual(counts[4], 19)

        self.load()
        self.assertEqual(
            [m.objects.count() for m in (DiningHall, Day, Period, Station, MenuItem, NutritionInfo, Allergen)],
            counts,
        )
        self.assertEqual(sorted(MenuItem.objects.values_list("id", flat=True)), item_ids)

    def test_reload_removes_what_is_no_longer_served(self):
        self.load()
        smaller = copy.deepcopy(lunch())
        stations = smaller["locationRecipesMap"]["dateSkuMap"][0]["stations"]
        del stations[1:]  # only True Balance is left
        stations[0]["skus"]["simple"].pop()
        self.load({LUNCH: smaller})
        self.assertEqual(Station.objects.count(), 1)
        self.assertEqual(MenuItem.objects.count(), 2)
        self.assertEqual(NutritionInfo.objects.count(), 2)

        self.load({})  # the hall closed after all
        self.assertEqual(Period.objects.count(), 0)
        self.assertEqual(MenuItem.objects.count(), 0)

    def test_other_days_and_halls_are_untouched(self):
        self.load()
        load_hall_day("runk", DAY, location(), {LUNCH: lunch()})
        load_hall_day("ohill", date(2026, 12, 17), location(), {})
        self.assertEqual(Day.objects.count(), 3)
        self.assertEqual(MenuItem.objects.filter(station__period__day__dining_hall__name="ohill").count(), 19)
        self.assertEqual(MenuItem.objects.count(), 38)

    def test_unknown_hall(self):
        with self.assertRaises(ValueError):
            load_hall_day("nowhere", DAY, location(), {})


class FakeResponse:
    def __init__(self, body, status_code=200):
        self.status_code = status_code
        self._body = body
        self.text = body if isinstance(body, str) else json.dumps(body)

    def json(self):
        if isinstance(self._body, str):
            raise ValueError("not JSON")
        return self._body


class FakeSession:
    def __init__(self, *responses):
        self.responses = list(responses)
        self.calls = []

    def get(self, url, params=None, headers=None, timeout=None):
        self.calls.append({"url": url, "params": params, "headers": headers, "timeout": timeout})
        return self.responses.pop(0)


class ClientTests(SimpleTestCase):
    def make_client(self, *responses):
        session = FakeSession(*responses)
        return scrapers.DiningHubClient(session=session, pause=0), session

    def test_request_shape(self):
        client, session = self.make_client(FakeResponse(fixture("recipes-null.json")))
        answer = client.get_location_recipes("runk", DAY, 16)
        self.assertIsNone(answer["locationRecipesMap"])  # null menu is not an error
        call = session.calls[0]
        self.assertEqual(call["url"], scrapers.ENDPOINT)
        self.assertEqual(call["params"]["operationName"], "getLocationRecipes")
        self.assertEqual(
            json.loads(call["params"]["variables"]),
            {"campusUrlKey": "campus", "locationUrlKey": "runk", "date": "2026-12-18",
             "mealPeriod": 16, "viewType": "DAILY"},
        )
        self.assertEqual(call["headers"]["x-api-key"], "ElevateAPIProd")
        self.assertEqual(call["headers"]["store"], "ch_virginia_en")
        self.assertEqual(call["timeout"], 30)

    def test_query_texts_match_the_saved_ones(self):
        for name, text in (
            ("getLocation.query.graphql", scrapers.GET_LOCATION_QUERY),
            ("getLocationRecipes.query.graphql", scrapers.GET_LOCATION_RECIPES_QUERY),
        ):
            saved = (FIXTURES / name).read_text(encoding="utf-8").strip()
            self.assertEqual(text, saved, name)

    def test_http_error(self):
        client, _ = self.make_client(FakeResponse("<h1>Error 450 Missing required input params</h1>", 450))
        with self.assertRaisesMessage(scrapers.DiningHubError, "HTTP 450"):
            client.get_location("runk")

    def test_graphql_error(self):
        client, _ = self.make_client(FakeResponse({"errors": [{"message": "Cannot query field"}], "data": None}))
        with self.assertRaisesMessage(scrapers.DiningHubError, "Cannot query field"):
            client.get_location("runk")

    def test_not_json(self):
        client, _ = self.make_client(FakeResponse("<html>", 200))
        with self.assertRaises(scrapers.DiningHubError):
            client.get_location("runk")

    def test_unknown_location(self):
        client, _ = self.make_client(FakeResponse({"data": {"getLocation": None}}))
        with self.assertRaises(scrapers.DiningHubError):
            client.get_location("nowhere")

    def test_every_meal_period_is_requested(self):
        null = fixture("recipes-null.json")
        client, session = self.make_client(*[FakeResponse(null) for _ in range(4)])
        menus = scrapers.fetch_menus(client, "ohill", DAY, location())
        self.assertEqual(list(menus), [10, 25, 16, 22])
        self.assertEqual(
            [json.loads(c["params"]["variables"])["mealPeriod"] for c in session.calls],
            [10, 25, 16, 22],
        )
        self.assertEqual(client.request_count, 4)
        self.assertEqual(menus[25]["variantProducts"], [])

    def test_variants_are_fetched_once(self):
        null = fixture("recipes-null.json")
        menu = fixture("recipes-ohill-2026-12-18-lunch.json")
        products = fixture("products-variants.json")
        # Lunch and dinner serve the same configurable products.
        client, session = self.make_client(
            FakeResponse(null), FakeResponse(menu), FakeResponse(products),
            FakeResponse(copy.deepcopy(menu)), FakeResponse(null),
        )
        menus = scrapers.fetch_menus(client, "ohill", DAY, location())
        operations = [c["params"]["operationName"] for c in session.calls]
        self.assertEqual(operations.count("getProducts"), 1)
        self.assertEqual(len(session.calls), 5)
        asked = json.loads(session.calls[2]["params"]["variables"])["skus"]
        self.assertEqual(asked, scrapers.variant_skus(menu["data"]["getLocationRecipes"], DAY))
        self.assertEqual(len(menus[25]["variantProducts"]), 6)
        self.assertEqual(len(menus[16]["variantProducts"]), 6)

    def test_products_are_asked_for_in_batches(self):
        skus = [f"sku{n}" for n in range(scrapers.PRODUCTS_PER_REQUEST + 1)]
        client, session = self.make_client(
            FakeResponse({"data": {"Catalog_products": [{"sku": "sku0"}]}}),
            FakeResponse({"data": {"Catalog_products": None}}),
        )
        self.assertEqual(client.get_products(skus), [{"sku": "sku0"}])
        self.assertEqual(len(session.calls), 2)


class FakeClient:
    """Stands in for DiningHubClient in the command; answers from fixtures."""

    def __init__(self, fail=False, **kwargs):
        self.request_count = 0
        self.fail = fail

    def get_location(self, key):
        self.request_count += 1
        if self.fail:
            raise scrapers.DiningHubError("getLocation: HTTP 500")
        return location()

    def get_products(self, skus):
        self.request_count += 1
        return [p for p in variant_products() if p["sku"] in skus]

    def get_location_recipes(self, key, day, meal_period_id):
        self.request_count += 1
        if key == scrapers.HALLS["ohill"] and meal_period_id == LUNCH and day == DAY:
            return lunch()
        return null_menu()


class CommandTests(TestCase):
    def run_command(self, *args, client=FakeClient):
        out = StringIO()
        with mock.patch("api.management.commands.scrape_menus.DiningHubClient", client):
            call_command("scrape_menus", *args, "--pause", "0", stdout=out, stderr=StringIO())
        return out.getvalue()

    def test_one_hall(self):
        output = self.run_command("--hall", "ohill", "--date", "2026-12-18")
        self.assertIn("ohill 2026-12-18: open 07:00-20:00", output)
        self.assertIn("Lunch (11:00-14:00): 3 stations, 19 items", output)
        self.assertIn("no menu: Breakfast, Dinner, Evening Snack", output)
        self.assertEqual(MenuItem.objects.count(), 19)

    def test_all_halls_and_running_twice(self):
        self.run_command("--date", "2026-12-18")
        output = self.run_command("--date", "2026-12-18")
        self.assertIn("newcomb 2026-12-18: no menus (closed)", output)
        self.assertEqual(DiningHall.objects.count(), 3)
        self.assertEqual(Day.objects.count(), 3)
        self.assertEqual(Period.objects.count(), 1)
        self.assertEqual(MenuItem.objects.count(), 19)

    def test_several_days(self):
        self.run_command("--hall", "ohill", "--date", "2026-12-17", "--days", "2")
        self.assertEqual(sorted(Day.objects.values_list("date", flat=True)), [date(2026, 12, 17), DAY])

    def test_failure_is_reported(self):
        with self.assertRaises(CommandError):
            self.run_command("--hall", "ohill", client=lambda **kw: FakeClient(fail=True))
        self.assertEqual(Day.objects.count(), 0)
