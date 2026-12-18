"""Read the dining site's hours of operation.

A hall's hours come as a list of schedules. One is the standard schedule;
the others are special schedules that replace it between two dates (breaks,
exam weeks). Each schedule lists meal periods with text such as
``"Mo-Fr 07:00-10:30; Sa-Su 08:00-10:30"`` or ``"Sa off"``.
"""
import re
from datetime import date, time

WEEKDAYS = ["Mo", "Tu", "We", "Th", "Fr", "Sa", "Su"]  # index = date.weekday()
ALL_DAY = "All Day"
CLOSED = time(0, 0)

_RULE = re.compile(r"^\s*([A-Za-z]{2})(?:\s*-\s*([A-Za-z]{2}))?\s+(.*)$")
_RANGE = re.compile(r"(\d{1,2}):(\d{2})\s*-\s*(\d{1,2}):(\d{2})")


def _time(hour: str, minute: str) -> time:
    return time(int(hour) % 24, int(minute))


def parse_opening_hours(text: str) -> dict[int, tuple[time, time]]:
    """Turn opening-hours text into ``{weekday: (start, end)}``.

    Weekdays are numbered as ``date.weekday()`` does (Monday is 0). Days that
    are "off" or not mentioned are left out. Text that cannot be read is
    skipped rather than raising, so one odd entry does not lose a whole menu.
    """
    hours: dict[int, tuple[time, time]] = {}
    for rule in (text or "").split(";"):
        match = _RULE.match(rule)
        if not match:
            continue
        first, last, rest = match.group(1).title(), match.group(2), match.group(3)
        if first not in WEEKDAYS:
            continue
        start_day = WEEKDAYS.index(first)
        end_day = start_day
        if last:
            if last.title() not in WEEKDAYS:
                continue
            end_day = WEEKDAYS.index(last.title())
        days = []
        day = start_day
        while True:  # a range may wrap around the week, e.g. "Sa-Mo"
            days.append(day)
            if day == end_day:
                break
            day = (day + 1) % 7
        ranges = _RANGE.findall(rest)
        for day in days:
            if not ranges:  # "off" or unreadable
                hours.pop(day, None)
                continue
            hours[day] = (_time(*ranges[0][:2]), _time(*ranges[-1][2:]))
    return hours


def _parse_date(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return None


def pick_schedule(schedules: list, day: date):
    """The special schedule covering ``day``, otherwise the standard one."""
    schedules = [s for s in (schedules or []) if isinstance(s, dict)]
    covering = []
    for schedule in schedules:
        start = _parse_date(schedule.get("start_date"))
        end = _parse_date(schedule.get("end_date"))
        if start and end and start <= day <= end:
            covering.append(((end - start).days, schedule))
    if covering:
        # If two special schedules overlap, the shorter one is more specific.
        return min(covering, key=lambda pair: pair[0])[1]
    for schedule in schedules:
        if schedule.get("type") == "standard":
            return schedule
    return None


def hours_for_day(location: dict, day: date) -> dict:
    """Hours of a hall on one date.

    Returns ``{"schedule": name or None, "open_time", "close_time",
    "periods": {meal period name: (start, end)}}``. A hall that is closed
    all day has both times at 00:00 and no periods, as before.
    """
    hours_of_operation = (location.get("aemAttributes") or {}).get("hoursOfOperation") or {}
    schedule = pick_schedule(hours_of_operation.get("schedule"), day)
    result = {"schedule": None, "open_time": CLOSED, "close_time": CLOSED, "periods": {}}
    if not schedule:
        return result
    result["schedule"] = schedule.get("name")

    all_day = None
    for entry in schedule.get("meal_periods") or []:
        name = (entry.get("meal_period") or "").strip()
        span = parse_opening_hours(entry.get("opening_hours")).get(day.weekday())
        if not name or not span:
            continue
        if name == ALL_DAY:
            all_day = span
        result["periods"][name] = span

    spans = [all_day] if all_day else list(result["periods"].values())
    if spans:
        result["open_time"] = min(s[0] for s in spans)
        result["close_time"] = max(s[1] for s in spans)
    return result
