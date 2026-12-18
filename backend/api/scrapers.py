"""Fetch menus from UVA's dining site (virginia.mydininghub.com).

The site reads its data from a GraphQL endpoint with plain GET requests.
This module is a small client for that endpoint: it only fetches and
returns the JSON the site returns. Turning that JSON into database rows is
the job of ``importers.py``.
"""
import json
import ssl
import time
from datetime import date
from pathlib import Path

import requests
import truststore
from requests.adapters import HTTPAdapter

ENDPOINT = (
    "https://api.elevate-dxp.com/api/mesh/"
    "c087f756-cc72-4649-a36f-3a41b700c519/graphql"
)
SITE_URL = "https://virginia.mydininghub.com"
CAMPUS_URL_KEY = "campus"

# Our hall names (used by the API and the frontend) -> the site's location keys.
HALLS = {
    "ohill": "observatory-hill-dining-room",
    "newcomb": "fresh-food-company",
    "runk": "runk",
}

# Every food location on the site (the three halls included), in the site's
# order: key, url_key, display_name, kind, address, description, has_menu,
# open_24_hours, menu_links, sort_order. The key is the short hall name for
# the halls and the site's url key for everything else.
LOCATIONS = json.loads((Path(__file__).parent / "locations.json").read_text(encoding="utf-8"))
LOCATIONS_BY_KEY = {entry["key"]: entry for entry in LOCATIONS}
_LOCATIONS_BY_URL_KEY = {entry["url_key"]: entry for entry in LOCATIONS}


def find_location(name: str) -> dict:
    """The registry entry for a key or a site url key."""
    entry = LOCATIONS_BY_KEY.get(name) or _LOCATIONS_BY_URL_KEY.get(name)
    if entry is None:
        raise ValueError(f"Unknown location: {name}")
    return entry


# Public values the site sends for every anonymous visitor. Without them the
# endpoint answers HTTP 450 "Missing required input params".
HEADERS = {
    "x-api-key": "ElevateAPIProd",
    "magento-website-code": "ch_virginia",
    "magento-store-code": "ch_virginia",
    "magento-store-view-code": "ch_virginia_en",
    "store": "ch_virginia_en",
    "magento-customer-group": "b6589fc6ab0dc82cf12099d1c2d40ab994e8410c",
    "aem-elevate-clientpath": "ch/virginia/en",
    "content-type": "application/json",
    "accept": "application/graphql-response+json,application/json;q=0.9",
    "origin": SITE_URL,
    "referer": SITE_URL + "/",
}

# Query texts exactly as the site sends them.
GET_LOCATION_QUERY = (
    "query "
    "getLocation($campus_url_key:String!$location_url_key:String!){getLocation(campusUrlKey:$campus_url_key "
    "locationUrlKey:$location_url_key){commerceAttributes{uid url_key address_line_1 "
    "address_line_2 city_locality state_province postal_code timezone display_menu_type "
    "display_in_menu_highlights display_favorite_recipes display_meal_calculator "
    "display_nutrition_information display_nml_oml display_minimized_recipes "
    "display_ingredients stations longitude latitude menu_preferences maxMenusDate "
    "is_display_price_on_the_menu is_display_price_zero "
    "is_display_product_images_on_the_menu hasActiveMenus children{id name description "
    "image position meal_period_overrides{meal_period_id name description "
    "__typename}__typename}allergens_intolerances menu_preferences meal_periods{id name "
    "position __typename}__typename}aemAttributes{name featuredLocation "
    "teaserAssetRef{...on AEM_ImageRef{_dynamicUrl width height "
    "__typename}__typename}mainAssetRef{...on AEM_ImageRef{_dynamicUrl width height "
    "__typename}__typename}logoAssetRef{...on AEM_ImageRef{_dynamicUrl width height "
    "__typename}__typename}globalPaymentMethods globalMobileOrderingMethods "
    "additionalMobileOrderingMethods additionalPaymentMethods mobileOrderingLink "
    "additionalInfo{html __typename}goodToKnow{name description{html __typename}_path "
    "__typename}wayfindingInstructions voc contacts{firstName lastName email jobTitle "
    "phone __typename}description{html plaintext __typename}announcement{html "
    "__typename}downloadHeading downloadDescription downloadAssets{...on "
    "AEM_DocumentRef{_id _path title __typename}__typename}hoursOfOperation{_path "
    "schedule __typename}mealPricing{schoolType description mealPeriodFees "
    "__typename}_path __typename}__typename}}"
)

GET_LOCATIONS_QUERY = (
    "query "
    "getLocations($campus_url_key:String!$location_category:[String]$limit:Int$isFeatured:Boolean$includeHiddenLocations:Boolean){getLocations(campusUrlKey:$campus_url_key "
    "locationCategory:$location_category limit:$limit isFeatured:$isFeatured "
    "includeHiddenLocations:$includeHiddenLocations){commerceAttributes{uid url_key "
    "address_line_1 address_line_2 city_locality state_province postal_code timezone "
    "longitude latitude location_category_ids building_name __typename}aemAttributes{name "
    "wayfindingInstructions featuredLocation hideOnMap teaserAssetRef{...on "
    "AEM_ImageRef{_dynamicUrl width height __typename}__typename}hoursOfOperation{_path "
    "schedule __typename}_path __typename}__typename}}"
)

GET_LOCATION_RECIPES_QUERY = (
    "query "
    "getLocationRecipes($campusUrlKey:String!$locationUrlKey:String!$date:String!$mealPeriod:Int$viewType:Commerce_MenuViewType!){getLocationRecipes(campusUrlKey:$campusUrlKey "
    "locationUrlKey:$locationUrlKey date:$date mealPeriod:$mealPeriod "
    "viewType:$viewType){locationRecipesMap{skus stationSkuMap{id skus "
    "__typename}dateSkuMap{date stations{id skus{simple configurable{sku variants "
    "__typename}__typename}__typename}__typename}__typename}products{items{id name sku "
    "images{label roles url __typename}attributes{name value __typename}...on "
    "Catalog_SimpleProductView{price{final{amount{currency value "
    "__typename}__typename}__typename}__typename}...on "
    "Catalog_ComplexProductView{options{title values{id title ...on "
    "Catalog_ProductViewOptionValueProduct{product{name sku attributes{name value "
    "__typename}price{final{amount{value currency "
    "__typename}__typename}__typename}__typename}__typename}__typename}__typename}__typename}__typename}__typename}__typename}}"
)

# Details of products by SKU. Used for the serving sizes ("variants") of
# configurable products, which the menu query lists but does not describe.
GET_PRODUCTS_QUERY = (
    "query getProducts($skus:[String]){Catalog_products(skus:$skus){"
    "__typename name sku attributes{name value}}}"
)
PRODUCTS_PER_REQUEST = 50  # keeps the request URL short


class DiningHubError(Exception):
    """The dining site could not be reached or answered with an error."""


class _SystemTrustAdapter(HTTPAdapter):
    """Verify HTTPS with the operating system's certificate store.

    Python's bundled certificate list does not know about certificates that a
    machine's administrator or security software has installed, so requests
    can fail on such machines. The system store is correct everywhere.
    """

    def init_poolmanager(self, *args, **kwargs):
        kwargs["ssl_context"] = truststore.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        return super().init_poolmanager(*args, **kwargs)


def make_session() -> requests.Session:
    session = requests.Session()
    session.mount("https://", _SystemTrustAdapter())
    return session


class DiningHubClient:
    def __init__(self, session=None, timeout=30, pause=1.0, max_requests=None):
        """``pause`` is the number of seconds to wait between two requests.

        ``max_requests``, when given, is a hard limit: a request past it
        raises instead of being sent.
        """
        self.session = session or make_session()
        self.timeout = timeout
        self.pause = pause
        self.max_requests = max_requests
        self.request_count = 0
        self._last_request = None

    def _wait(self):
        if self._last_request is not None and self.pause > 0:
            remaining = self.pause - (time.monotonic() - self._last_request)
            if remaining > 0:
                time.sleep(remaining)

    def query(self, query: str, operation_name: str, variables: dict) -> dict:
        if self.max_requests is not None and self.request_count >= self.max_requests:
            raise DiningHubError(f"{operation_name}: request limit of {self.max_requests} reached")
        """Run one GraphQL query and return the content of its ``data`` key."""
        self._wait()
        params = {
            "query": query,
            "operationName": operation_name,
            "variables": json.dumps(variables, separators=(",", ":")),
        }
        try:
            response = self.session.get(
                ENDPOINT, params=params, headers=HEADERS, timeout=self.timeout
            )
        except requests.RequestException as exc:
            raise DiningHubError(f"{operation_name}: request failed: {exc}") from exc
        finally:
            self._last_request = time.monotonic()
            self.request_count += 1

        if response.status_code != 200:
            raise DiningHubError(
                f"{operation_name}: HTTP {response.status_code}: "
                f"{response.text[:200].strip()}"
            )
        try:
            body = response.json()
        except ValueError as exc:
            raise DiningHubError(f"{operation_name}: response is not JSON") from exc
        if not isinstance(body, dict):
            raise DiningHubError(f"{operation_name}: unexpected response shape")
        if body.get("errors"):
            messages = "; ".join(
                str(e.get("message", e)) if isinstance(e, dict) else str(e)
                for e in body["errors"]
            )
            raise DiningHubError(f"{operation_name}: GraphQL error: {messages[:300]}")
        data = body.get("data")
        if not isinstance(data, dict):
            raise DiningHubError(f"{operation_name}: response has no data")
        return data

    def get_locations(self) -> dict:
        """Every location of the campus with its hours, in one request.

        Returns ``{url key: location}``. These answers carry the hours of
        operation but not the meal periods or stations; those need
        ``get_location``.
        """
        data = self.query(GET_LOCATIONS_QUERY, "getLocations", {"campus_url_key": CAMPUS_URL_KEY})
        locations = data.get("getLocations")
        if not isinstance(locations, list) or not locations:
            raise DiningHubError("getLocations: no locations in the response")
        found = {}
        for location in locations:
            key = ((location or {}).get("commerceAttributes") or {}).get("url_key")
            if key:
                found[key] = location
        return found

    def get_location(self, location_url_key: str) -> dict:
        """Stations, meal periods and hours of one dining hall."""
        data = self.query(
            GET_LOCATION_QUERY,
            "getLocation",
            {"campus_url_key": CAMPUS_URL_KEY, "location_url_key": location_url_key},
        )
        location = data.get("getLocation")
        if not location or not location.get("commerceAttributes"):
            raise DiningHubError(f"getLocation: no location '{location_url_key}'")
        return location

    def get_location_recipes(self, location_url_key: str, day: date, meal_period_id: int) -> dict:
        """The menu of one hall, date and meal period.

        When the hall serves nothing then, ``locationRecipesMap`` and
        ``products`` are both null. That is a normal answer, not an error.
        """
        data = self.query(
            GET_LOCATION_RECIPES_QUERY,
            "getLocationRecipes",
            {
                "campusUrlKey": CAMPUS_URL_KEY,
                "locationUrlKey": location_url_key,
                "date": day.isoformat(),
                "mealPeriod": int(meal_period_id),
                "viewType": "DAILY",
            },
        )
        return data.get("getLocationRecipes") or {}

    def get_products(self, skus: list) -> list:
        """Details (name and attributes) of products, asked for by SKU."""
        skus = list(dict.fromkeys(skus))
        products = []
        for start in range(0, len(skus), PRODUCTS_PER_REQUEST):
            batch = skus[start:start + PRODUCTS_PER_REQUEST]
            data = self.query(GET_PRODUCTS_QUERY, "getProducts", {"skus": batch})
            products.extend(p for p in data.get("Catalog_products") or [] if p)
        return products


def location_url_key(hall_name: str) -> str:
    """The site's url key for one of our keys (or for a url key itself)."""
    try:
        return find_location(hall_name)["url_key"]
    except ValueError:
        raise ValueError(
            f"Unknown hall name: {hall_name}. Options: {', '.join(LOCATIONS_BY_KEY)}"
        ) from None


def meal_periods(location: dict) -> list[dict]:
    """The hall's own meal periods (id and name), in the site's order."""
    periods = (location.get("commerceAttributes") or {}).get("meal_periods") or []
    return sorted(periods, key=lambda p: p.get("position") or 0)


def variant_skus(recipes: dict, day: date) -> list:
    """SKUs of the serving sizes of the configurable products on a menu."""
    entries = ((recipes or {}).get("locationRecipesMap") or {}).get("dateSkuMap") or []
    skus = []
    for entry in entries:
        if entry.get("date") != day.isoformat():
            continue
        for station in entry.get("stations") or []:
            for product in (station.get("skus") or {}).get("configurable") or []:
                skus.extend(product.get("variants") or [])
    return list(dict.fromkeys(skus))


def fetch_menus(client: DiningHubClient, hall_name: str, day: date, location: dict) -> dict:
    """Fetch the menu of every meal period of a hall for one date.

    Returns ``{meal period id: getLocationRecipes answer}``. Each period has to
    be asked for by its own id; there is no "all periods" request.

    Configurable products (build-your-own items and items with several serving
    sizes) come without nutrition; that is only on their variants. Those are
    fetched too and added to each answer under the key ``variantProducts``.
    """
    try:
        key = location_url_key(hall_name)
    except ValueError:  # a location the site added: its key is its url key
        key = hall_name
    menus = {}
    fetched = {}  # variants are shared between meal periods; ask once
    for period in meal_periods(location):
        recipes = client.get_location_recipes(key, day, period["id"])
        wanted = variant_skus(recipes, day)
        new = [sku for sku in wanted if sku not in fetched]
        if new:
            fetched.update(dict.fromkeys(new))
            fetched.update({p["sku"]: p for p in client.get_products(new) if p.get("sku")})
        recipes["variantProducts"] = [fetched[sku] for sku in wanted if fetched.get(sku)]
        menus[period["id"]] = recipes
    return menus
