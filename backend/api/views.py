from datetime import datetime

from django.db.models import Exists, OuterRef, Prefetch
from django.shortcuts import render
from rest_framework.response import Response
from rest_framework.decorators import api_view
from rest_framework import status
from .models import DiningHall, Day, Period, Station, MenuItem
from .serializers import PeriodSerializer
from django.utils import timezone

PERIOD_NAME_MAP = {
    "breakfast": "Breakfast",
    "lunch": "Lunch",
    "dinner": "Dinner",
    "late_night": "Late Night",
    "brunch": "Brunch",
    "all_day": "All Day",
}

HALL_NAME_MAP = {
    "ohill": "ohill",
    "newcomb": "newcomb",
    "runk": "runk",
}

# Order of the location list: dining halls first, then the smaller places.
KIND_ORDER = [
    "dining_hall", "cafe", "counter", "brand",
    "market", "convenience", "food_truck", "other",
]


def _period_key(name):
    """Period name as the key the frontend sends back: "Late Night" -> "late_night"."""
    return name.lower().replace(" ", "_")


def _campus_now():
    """The current time on campus (TIME_ZONE), which is how menus are stored."""
    return timezone.localtime()


def _requested_date(request):
    """The day a request asks about: (date, None), or (None, a 400 response).

    Defaults to today's date on campus; ?date=YYYY-MM-DD picks another day.
    """
    raw = request.query_params.get("date", "").strip()
    if not raw:
        return _campus_now().date(), None
    try:
        return datetime.strptime(raw, "%Y-%m-%d").date(), None
    except ValueError:
        return None, Response(
            {"error": f"Invalid date '{raw}'. Use YYYY-MM-DD, for example 2026-01-31."},
            status=status.HTTP_400_BAD_REQUEST,
        )


def _find_location(key):
    """The location with this key, or None. Any DiningHall row counts, not only the three halls."""
    location = DiningHall.objects.filter(name=key).order_by("id").first()
    if location is None:
        location = DiningHall.objects.filter(url_key=key).order_by("id").first()
    return location


def _unknown_location(key):
    return Response(
        {"error": f"Unknown location '{key}'. See /api/locations/ for the valid keys."},
        status=status.HTTP_404_NOT_FOUND,
    )


def _not_loaded(hall_name, target, today):
    when = "today" if target == today else str(target)
    return Response(
        {"error": f"Menu data for {hall_name} could not be loaded for {when}. Please try again later."},
        status=status.HTTP_404_NOT_FOUND,
    )


def _is_open_at(day, now_time):
    """Whether a location is open at a campus clock time on the given Day."""
    if day.is_24_hours:
        return True
    if day.is_closed:
        return False
    if day.open_time == day.close_time:
        return False
    if day.close_time < day.open_time:
        # Closes after midnight: open late in the evening and early in the morning.
        return now_time >= day.open_time or now_time < day.close_time
    return day.open_time <= now_time < day.close_time


@api_view(["GET"])
def hello_world(request):
    return Response({"message": "Hello from your API!"})

@api_view(["GET"])
def locations(request):
    """Every food location with its hours and meal periods for one day."""
    target, error = _requested_date(request)
    if error:
        return error

    now = _campus_now()
    is_today = target == now.date()

    periods = Period.objects.annotate(
        has_items=Exists(MenuItem.objects.filter(station__period=OuterRef("pk")))
    ).order_by("start_time", "id")
    days = Day.objects.filter(date=target).order_by("id").prefetch_related(
        Prefetch("periods", queryset=periods)
    )
    halls = list(
        DiningHall.objects.prefetch_related(
            Prefetch("days", queryset=days, to_attr="days_on_date")
        )
    )

    def sort_key(hall):
        kind = KIND_ORDER.index(hall.kind) if hall.kind in KIND_ORDER else len(KIND_ORDER)
        return (kind, hall.sort_order, (hall.display_name or hall.name).lower(), hall.id)

    out = []
    for hall in sorted(halls, key=sort_key):
        day = hall.days_on_date[0] if hall.days_on_date else None
        if day is None:
            today_out = {
                "loaded": False,
                "is_closed": None,
                "is_24_hours": None,
                "open_time": None,
                "close_time": None,
                "periods": [],
            }
            is_open_now = None
        else:
            today_out = {
                "loaded": True,
                "is_closed": day.is_closed,
                "is_24_hours": day.is_24_hours,
                "open_time": str(day.open_time),
                "close_time": str(day.close_time),
                "periods": [
                    {
                        "key": _period_key(p.name),
                        "name": p.name,
                        "start_time": str(p.start_time),
                        "end_time": str(p.end_time),
                        "has_items": p.has_items,
                    }
                    for p in day.periods.all()
                ],
            }
            is_open_now = _is_open_at(day, now.time()) if is_today else None

        out.append({
            "key": hall.name,
            "name": hall.display_name or hall.name,
            "kind": hall.kind,
            "address": hall.address,
            "description": hall.description,
            "has_menu": hall.has_menu,
            "menu_links": hall.menu_links or [],
            "today": today_out,
            "is_open_now": is_open_now,
        })

    return Response({"date": str(target), "locations": out})


@api_view(["GET"])
def menu_info(request):
    # Get query parameters
    period_param = request.query_params.get('period', '').lower()
    hall_param = request.query_params.get('hall', '').lower()

    # Validate parameters
    if not period_param or not hall_param:
        return Response(
            {"error": "Both 'period' and 'hall' parameters are required. Example: /menu_info/?period=breakfast&hall=ohill"},
            status=status.HTTP_400_BAD_REQUEST
        )

    target, error = _requested_date(request)
    if error:
        return error
    today = _campus_now().date()

    period_name = PERIOD_NAME_MAP.get(period_param, period_param)

    try:
        # Any location in the database, not only the three dining halls
        dining_hall = _find_location(hall_param)
        if dining_hall is None:
            return _unknown_location(hall_param)
        hall_name = dining_hall.name

        day = Day.objects.filter(dining_hall=dining_hall, date=target).order_by("id").first()

        if not day:
            return _not_loaded(hall_name, target, today)

        # Find the period for this day. Period names come from the dining
        # site, so first match the key exactly as available_periods builds
        # it, then fall back to the well-known names.
        day_periods = list(Period.objects.filter(day=day).order_by("id"))
        period = next(
            (p for p in day_periods if _period_key(p.name) == period_param), None
        )
        if period is None and period_param in PERIOD_NAME_MAP:
            period = Period.objects.filter(
                day=day,
                name__icontains=period_name
            ).order_by("id").first()

        if period is None and period_param not in PERIOD_NAME_MAP:
            valid_keys = list(PERIOD_NAME_MAP.keys()) + [
                _period_key(p.name) for p in day_periods
                if _period_key(p.name) not in PERIOD_NAME_MAP
            ]
            return Response(
                {"error": f"Invalid period. Must be one of: {', '.join(valid_keys)}"},
                status=status.HTTP_400_BAD_REQUEST
            )

        if not period:
            # Show what periods are available
            return Response(
                {
                    "error": f"No {period_name} menu found for {hall_name} on {target}",
                    "available_periods": [p.name for p in day_periods]
                },
                status=status.HTTP_404_NOT_FOUND
            )

        # Load the whole menu in a fixed number of queries, whatever its size
        items = MenuItem.objects.order_by("id").prefetch_related(
            "allergens", "nutrition_info"
        )
        stations = Station.objects.order_by("id").prefetch_related(
            Prefetch("menu_items", queryset=items)
        )
        period = Period.objects.prefetch_related(
            Prefetch("stations", queryset=stations)
        ).get(pk=period.pk)

        # Serialize and return the data
        serializer = PeriodSerializer(period)

        return Response({
            "dining_hall": hall_name,
            "date": str(target),
            "day_name": day.day_name,
            "hall_hours": {
                "open_time": str(day.open_time),
                "close_time": str(day.close_time)
            },
            "period": serializer.data
        })

    except Exception as e:
        return Response(
            {"error": f"An error occurred: {str(e)}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )

@api_view(["GET"])
def available_periods(request):
    hall_param = request.query_params.get("hall", "").lower()

    if not hall_param:
        return Response(
            {"error": "The 'hall' parameter is required. Example: /available_periods/?hall=ohill"},
            status=status.HTTP_400_BAD_REQUEST
        )

    target, error = _requested_date(request)
    if error:
        return error
    today = _campus_now().date()

    try:
        # Any location in the database, not only the three dining halls
        dining_hall = _find_location(hall_param)
        if dining_hall is None:
            return _unknown_location(hall_param)
        hall_name = dining_hall.name

        day = Day.objects.filter(dining_hall=dining_hall, date=target).order_by("id").first()
        if not day:
            return _not_loaded(hall_name, target, today)

        # Get all periods for this day
        periods = day.periods.all().order_by("start_time")

        # Convert period names into keys: "Breakfast" → "breakfast"
        periods_out = [
            {
                "key": _period_key(p.name),
                "name": p.name
            }
            for p in periods
        ]

        return Response({
            "dining_hall": hall_name,
            "date": str(target),
            "periods": periods_out
        })

    except Exception as e:
        return Response(
            {"error": f"An error occurred: {str(e)}"},
            status=status.HTTP_500_INTERNAL_SERVER_ERROR
        )
