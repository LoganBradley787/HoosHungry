"""Store menus fetched by ``scrapers.py`` in the database."""
from collections import defaultdict
from datetime import date
from decimal import Decimal, InvalidOperation

from django.db import transaction

from .hours import CLOSED, hours_for_day
from .models import Allergen, Day, DiningHall, MenuItem, NutritionInfo, Period, Station
from .scrapers import LOCATIONS, SITE_URL, find_location, meal_periods

# The site's allergen ids (from its store configuration).
ALLERGEN_NAMES = {
    "39": "Eggs",
    "42": "Fish",
    "45": "Milk",
    "48": "Peanuts",
    "51": "Sesame",
    "54": "Shellfish",
    "57": "Soy",
    "60": "Tree Nuts",
    "63": "Wheat",
}
UNKNOWN_ALLERGENS = "Information Not Available"

# The site's diet tag ids.
VEGAN = "96"
VEGETARIAN = "99"
MADE_WITHOUT_GLUTEN = "78"

# NutritionInfo field -> the site's attribute name.
NUTRITION_FIELDS = {
    "calories": "calories",
    "protein": "protein",
    "total_carbohydrates": "total_carbohydrates",
    "cholesterol": "cholesterol",
    "total_fat": "total_fat",
    "trans_fat": "trans_fat",
    "saturated_fat": "saturated_fat",
    "total_sugars": "sugars",
    "dietary_fiber": "dietary_fiber",
    "sodium": "sodium",
}


def id_list(value) -> list[str]:
    """Normalise a list of ids from the site.

    The site sends a plain string when there is one id, a list when there are
    several, and "0" (or nothing) when there are none.
    """
    if value is None:
        return []
    values = value if isinstance(value, list) else [value]
    return [str(v).strip() for v in values if str(v).strip() not in ("", "0")]


def _decimal(value):
    if value is None or isinstance(value, (list, dict)) or str(value).strip() == "":
        return None
    try:
        number = Decimal(str(value).strip()).quantize(Decimal("0.01"))
    except (InvalidOperation, ValueError):
        return None
    if not number.is_finite() or abs(number) >= Decimal("1000000"):
        return None
    return number


def _text(value) -> str:
    return value.strip() if isinstance(value, str) else ""


def _attributes(product: dict) -> dict:
    return {a.get("name"): a.get("value") for a in product.get("attributes") or [] if a}


def parse_product(product: dict) -> dict:
    """Pick the fields we store out of one product of the site."""
    attributes = _attributes(product)
    tags = id_list(attributes.get("recipe_attributes"))
    statement = _text(attributes.get("allergen_statement"))

    allergens = [
        ALLERGEN_NAMES[i]
        for i in id_list(attributes.get("allergens_intolerances"))
        if i in ALLERGEN_NAMES
    ]
    if "allergens_intolerances" not in attributes and statement.lower().startswith("contains:"):
        # Some products only carry the text, e.g. "Contains: Wheat, Soy".
        known = {name.lower(): name for name in ALLERGEN_NAMES.values()}
        for word in statement.split(":", 1)[1].split(","):
            name = known.get(word.strip().lower())
            if name and name not in allergens:
                allergens.append(name)
    if "information is not available" in statement.lower():
        allergens.append(UNKNOWN_ALLERGENS)

    nutrition = {
        field: _decimal(attributes.get(source))
        for field, source in NUTRITION_FIELDS.items()
    }
    # Some locations publish names and descriptions only: no nutrition, and an
    # allergen statement that is blank or a bare "Contains:". Their "0" is
    # "nobody entered anything", not "no allergens".
    blank_statement = statement.rstrip(":").strip().lower() in ("", "contains")
    if not allergens and blank_statement and all(v is None for v in nutrition.values()):
        allergens.append(UNKNOWN_ALLERGENS)

    try:
        position = float(attributes.get("position_in_menu"))
    except (TypeError, ValueError):
        position = float("inf")

    return {
        "sku": product.get("sku"),
        "name": (_text(attributes.get("marketing_name")) or _text(product.get("name")) or "Unnamed Item")[:200],
        "description": _text(attributes.get("marketing_description")),
        "ingredients": _text(attributes.get("recipe_ingredients")),
        "serving_size": _text(attributes.get("serving_combined"))[:100] or None,
        "nutrition": nutrition,
        "allergens": allergens,
        "is_vegan": VEGAN in tags,
        "is_vegetarian": VEGETARIAN in tags or VEGAN in tags,
        # is_gluten means "may contain gluten": true unless the site tags the
        # item "Made Without Gluten".
        "is_gluten": MADE_WITHOUT_GLUTEN not in tags,
        "hidden": _text(attributes.get("is_hide_from_web_menu")).lower() == "yes",
        "position": position,
    }


# Serving sizes that are reference weights or whole batches, not a portion.
_REFERENCE_SERVINGS = {"1 pound", "1 lb", "1 ozw", "1 oz"}
_BULK_UNITS = {"pound", "lb", "sheet", "pan", "gallon", "quart", "batch", "loaf", "case", "whole"}


def pick_variant(variants: list):
    """Choose the serving size whose nutrition we store for a configurable product.

    The site offers several (for example "1 pound", "1 ozw" and "1/4 cup") and
    we keep one row per item. Reference weights and whole batches are set
    aside when a portion-like serving exists; of what is left, the smallest
    (fewest calories) is taken. The chosen serving is stored with the numbers.
    """
    if not variants:
        return None

    def serving(variant):
        return _text(_attributes(variant).get("serving_combined")).lower()

    def calories(variant):
        number = _decimal(_attributes(variant).get("calories"))
        return number if number is not None else Decimal("Infinity")

    pool = list(variants)
    for unwanted in (
        lambda text: text in _REFERENCE_SERVINGS,
        lambda text: bool(_BULK_UNITS.intersection(text.split())),
    ):
        kept = [v for v in pool if not unwanted(serving(v))]
        if kept:
            pool = kept
    return min(pool, key=calories)


def merge_variant(parent, variant):
    """One product from a configurable parent and its chosen variant.

    The parent carries the name and tags, the variant the nutrition and
    serving size. Either may be absent.
    """
    if parent is None or variant is None:
        return parent or variant
    merged = _attributes(parent)
    for name, value in _attributes(variant).items():
        if merged.get(name) in (None, "", []):  # the parent wins where it has a value
            merged[name] = value
    return {
        "sku": parent.get("sku"),
        "name": parent.get("name") or variant.get("name"),
        "attributes": [{"name": n, "value": v} for n, v in merged.items()],
    }


def parse_menu(recipes: dict, day: date) -> dict:
    """Turn one getLocationRecipes answer into ``{"stations", "missing"}``.

    ``stations`` is a list of ``(station id, [parsed product, ...])`` for the
    given date. ``missing`` counts SKUs listed for a station that have no
    product in the answer. A null menu gives no stations.
    """
    recipes = recipes or {}
    recipes_map = recipes.get("locationRecipesMap") or {}
    products = {
        p["sku"]: p
        for p in (recipes.get("products") or {}).get("items") or []
        if p and p.get("sku")
    }
    variants = {p["sku"]: p for p in recipes.get("variantProducts") or [] if p and p.get("sku")}
    entries = recipes_map.get("dateSkuMap") or []
    entry = next((e for e in entries if e.get("date") == day.isoformat()), None)

    stations, missing = [], 0
    for station in (entry or {}).get("stations") or []:
        skus = station.get("skus") or {}
        # Simple products, then "configurable" ones (build-your-own items and
        # items offered in several serving sizes), listed under a parent SKU.
        wanted = [(sku, None) for sku in skus.get("simple") or []]
        wanted += [(c.get("sku"), c.get("variants") or []) for c in skus.get("configurable") or [] if c]
        items, seen = [], set()
        for sku, variant_list in wanted:
            if not sku or sku in seen:
                continue
            seen.add(sku)
            product = products.get(sku)
            if variant_list is not None:
                chosen = pick_variant([variants[v] for v in variant_list if v in variants])
                product = merge_variant(product, chosen)
            if product is None:
                missing += 1
                continue
            parsed = parse_product(product)
            if not parsed["hidden"]:
                items.append(parsed)
        items.sort(key=lambda item: item["position"])
        if items:
            stations.append((str(station.get("id")), items))
    return {"stations": stations, "missing": missing}


def _save_items(station: Station, items: list, allergen_cache: dict) -> None:
    """Make the station's menu items match ``items``, reusing existing rows."""
    existing = defaultdict(list)
    for menu_item in station.menu_items.order_by("id"):
        existing[menu_item.item_name].append(menu_item)

    for item in items:
        same_name = existing.get(item["name"])
        menu_item = same_name.pop(0) if same_name else MenuItem(station=station)
        menu_item.item_name = item["name"]
        menu_item.item_description = item["description"]
        menu_item.ingredients = item["ingredients"]
        menu_item.is_vegan = item["is_vegan"]
        menu_item.is_vegetarian = item["is_vegetarian"]
        menu_item.is_gluten = item["is_gluten"]
        menu_item.save()

        allergens = []
        for name in item["allergens"]:
            if name not in allergen_cache:
                allergen_cache[name], _ = Allergen.objects.get_or_create(name=name)
            allergens.append(allergen_cache[name])
        menu_item.allergens.set(allergens)

        NutritionInfo.objects.update_or_create(
            menu_item=menu_item,
            defaults={**item["nutrition"], "serving_size": item["serving_size"]},
        )

    for leftovers in existing.values():
        for menu_item in leftovers:
            menu_item.delete()


def _summary(key: str, day: date, hours: dict) -> dict:
    return {
        "hall": key,
        "date": day,
        "schedule": hours["schedule"],
        "open_time": hours["open_time"],
        "close_time": hours["close_time"],
        "is_closed": hours["is_closed"],
        "is_24_hours": hours["is_24_hours"],
        "periods": [],
        "empty": [],
    }


def site_has_menu(location: dict) -> bool:
    """Whether the site publishes a menu for a location, from its getLocation answer.

    A location has a menu when it lists at least one meal period, even when
    the site says ``hasActiveMenus: false`` (as it does between terms): such a
    location stays on the Menu page, which then shows that no menu is posted.
    """
    commerce = (location or {}).get("commerceAttributes") or {}
    return bool(commerce.get("meal_periods"))


def _site_address(commerce: dict) -> str:
    street = ", ".join(_text(commerce.get(f)) for f in ("address_line_1", "address_line_2") if _text(commerce.get(f)))
    region = " ".join(_text(commerce.get(f)) for f in ("state_province", "postal_code") if _text(commerce.get(f)))
    return ", ".join(part for part in (street, _text(commerce.get("city_locality")), region) if part)


def add_site_location(url_key: str, listed: dict, detail: dict = None) -> dict:
    """Store a location that the site lists but the registry does not know.

    ``listed`` is its entry in the getLocations answer, ``detail`` its
    getLocation answer when there is one (the only place with a description).
    Everything comes from the site. ``has_menu`` is not set here: loading the
    location's day does that. Returns the location in the registry's shape.
    """
    commerce = {**((listed or {}).get("commerceAttributes") or {}), **((detail or {}).get("commerceAttributes") or {})}
    aem = {**((listed or {}).get("aemAttributes") or {}), **((detail or {}).get("aemAttributes") or {})}
    description = aem.get("description") or {}
    hall = DiningHall.objects.filter(name=url_key).first()
    values = {
        "scrape_url": f"{SITE_URL}/locations/{url_key}",
        "display_name": (_text(aem.get("name")) or (hall.display_name if hall else "") or url_key)[:200],
        "url_key": url_key,
        "kind": "other",
        "address": _site_address(commerce)[:300] or (hall.address if hall else ""),
        "description": _text(description.get("plaintext") if isinstance(description, dict) else None)
        or (hall.description if hall else ""),
        "menu_links": [],
        "sort_order": len(LOCATIONS),
    }
    DiningHall.objects.update_or_create(name=url_key, defaults=values)
    return location_entry(url_key)


def location_entry(name: str) -> dict:
    """The location's entry: from the registry, else from a row the site added."""
    try:
        return find_location(name)
    except ValueError:
        hall = (
            DiningHall.objects.filter(name=name).order_by("id").first()
            or DiningHall.objects.filter(url_key=name).order_by("id").first()
        )
        if hall is None:
            raise
    return {
        "key": hall.name,
        "url_key": hall.url_key or hall.name,
        "display_name": hall.display_name or hall.name,
        "kind": hall.kind,
        "address": hall.address,
        "description": hall.description,
        "has_menu": hall.has_menu,
        "open_24_hours": False,
        "menu_links": hall.menu_links,
        "sort_order": hall.sort_order,
    }


def _save_day(entry: dict, day: date, hours: dict, has_menu=None) -> Day:
    """Store the location and its hours for one date.

    For a registry location the registry's values are written; for one the
    site added, its stored values are kept. ``has_menu`` is what the site
    says today; ``None`` (the check failed or was skipped) keeps the stored
    value, or the registry's default for a new row.

    Must run inside a transaction. Returns the Day row.
    """
    defaults = {
        "scrape_url": f"{SITE_URL}/locations/{entry['url_key']}",
        "display_name": entry["display_name"][:200],
        "url_key": entry["url_key"],
        "kind": entry["kind"],
        "address": entry["address"][:300],
        "description": entry["description"],
        "menu_links": entry["menu_links"],
        "sort_order": entry["sort_order"],
    }
    if has_menu is not None:
        defaults["has_menu"] = has_menu
    hall, _ = DiningHall.objects.update_or_create(
        name=entry["key"],
        defaults=defaults,
        create_defaults={**defaults, "has_menu": entry["has_menu"] if has_menu is None else has_menu},
    )
    # Lock the row so two imports of the same location wait for each other.
    DiningHall.objects.select_for_update().get(pk=hall.pk)

    day_obj = Day.objects.filter(dining_hall=hall, date=day).order_by("id").first()
    if day_obj is None:
        day_obj = Day(dining_hall=hall, date=day)
    else:
        Day.objects.filter(dining_hall=hall, date=day).exclude(pk=day_obj.pk).delete()
    day_obj.day_name = day.strftime("%A")
    day_obj.open_time = hours["open_time"]
    day_obj.close_time = hours["close_time"]
    day_obj.is_closed = hours["is_closed"]
    day_obj.is_24_hours = hours["is_24_hours"]
    day_obj.save()
    return day_obj


def load_location_hours(name: str, day: date, location: dict, has_menu=None) -> dict:
    """Store only the hours of one location for one date.

    ``location`` is the location's entry of the site's getLocations (or
    getLocation) answer. The Day row is created or updated; menus already
    stored for that day are left alone, and the hours of their Period rows
    are refreshed where the schedule names them.

    ``has_menu`` is what the site says about the location's menu (see
    ``site_has_menu``), or ``None`` to keep the stored value.

    Returns the same summary as ``load_hall_day``, with no periods.
    """
    entry = location_entry(name)
    hours = hours_for_day(location, day, entry["open_24_hours"])
    summary = _summary(entry["key"], day, hours)
    with transaction.atomic():
        day_obj = _save_day(entry, day, hours, has_menu)
        for period_obj in day_obj.periods.all():
            span = hours["periods"].get(period_obj.name)
            if span and (period_obj.start_time, period_obj.end_time) != span:
                period_obj.start_time, period_obj.end_time = span
                period_obj.save(update_fields=["start_time", "end_time"])
    return summary


def load_hall_day(hall_name: str, day: date, location: dict, menus: dict, has_menu=None) -> dict:
    """Store one hall's menus for one date.

    ``location`` is the site's getLocation answer and ``menus`` maps meal
    period id to its getLocationRecipes answer. Running this again with the
    same data changes nothing: rows are matched and updated in place (so menu
    item ids stay the same), and rows that are no longer served are removed.
    A meal period without a menu gets no Period row. ``has_menu`` is stored
    on the location as in ``load_location_hours``.

    Returns a summary: ``{"hall", "date", "open_time", "close_time",
    "schedule", "periods": [{"name", "vendor_id", "start_time", "end_time",
    "stations", "items", "missing", "hours_known"}], "empty": [names]}``.
    """
    try:
        entry = location_entry(hall_name)
    except ValueError:
        raise ValueError("Invalid dining hall name") from None
    hall_name = entry["key"]

    commerce = location.get("commerceAttributes") or {}
    station_names = {str(c.get("id")): c.get("name") for c in commerce.get("children") or []}
    station_order = {str(c.get("id")): c.get("position") or 0 for c in commerce.get("children") or []}
    hours = hours_for_day(location, day, entry["open_24_hours"])
    summary = _summary(hall_name, day, hours)

    with transaction.atomic():
        day_obj = _save_day(entry, day, hours, has_menu)

        allergen_cache = {}
        kept_periods = []
        for period in meal_periods(location):
            period_id, period_name = period.get("id"), period.get("name") or ""
            menu = parse_menu(menus.get(period_id), day)
            if not menu["stations"]:
                summary["empty"].append(period_name)
                continue

            span = hours["periods"].get(period_name)
            start_time, end_time = span or (CLOSED, CLOSED)
            period_obj = (
                Period.objects.filter(day=day_obj, vendor_id=str(period_id)).order_by("id").first()
                or Period(day=day_obj, vendor_id=str(period_id))
            )
            period_obj.name = period_name
            period_obj.start_time = start_time
            period_obj.end_time = end_time
            period_obj.save()
            kept_periods.append(period_obj.pk)

            kept_stations, item_count = [], 0
            stations = sorted(menu["stations"], key=lambda s: station_order.get(s[0], 0))
            for station_id, items in stations:
                station_obj = (
                    Station.objects.filter(period=period_obj, number=station_id).order_by("id").first()
                    or Station(period=period_obj, number=station_id)
                )
                station_obj.name = (station_names.get(station_id) or f"Station {station_id}")[:100]
                station_obj.save()
                kept_stations.append(station_obj.pk)
                _save_items(station_obj, items, allergen_cache)
                item_count += len(items)
            period_obj.stations.exclude(pk__in=kept_stations).delete()

            summary["periods"].append({
                "name": period_name,
                "vendor_id": str(period_id),
                "start_time": start_time,
                "end_time": end_time,
                "hours_known": span is not None,
                "stations": len(stations),
                "items": item_count,
                "missing": menu["missing"],
            })
        day_obj.periods.exclude(pk__in=kept_periods).delete()

    return summary
