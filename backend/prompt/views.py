import json
import logging
import re
import zoneinfo
from datetime import date as date_type, datetime, timedelta

import anthropic
from django.conf import settings
from django.db import transaction
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView
from rest_framework import status

from api.models import Day
from plans.models import Plan, DailyMealPlan
from .models import ChatSession, ChatMessage

logger = logging.getLogger(__name__)


SYSTEM_PROMPT_STATIC = """\
You are CavBot, a friendly dining assistant for UVA students. \
Help them find meals matching their nutritional goals from today's actual menus at UVA dining locations.

Today is {date}.

AVAILABLE MENU ITEMS, grouped under a heading per location and meal period ("## Location name | period"). \
One item per line, pipe-delimited: id|name|station|cal|pro|carb|fat|vegan|vegetarian|gf|allergens
{menu_data}

How to read the menu:
- Name a place by the location name in its heading, in your message and in "dining_hall".
- allergens lists every allergen the menu reports for the item (such as Wheat, Milk, Soy), or "none listed". \
"allergens unknown" means the menu gives no allergen information for that item: say so, and never \
describe it as free of any allergen. A "?" under gf means the same.
- A "?" under cal, pro, carb or fat means that value is unknown, not zero. An item with "?" under cal has \
nutrition unknown: you may mention it is on the menu, but say its nutrition is not available, never state or \
estimate numbers for it, and never include it in "suggestions".

When suggesting specific items, respond ONLY with valid JSON in this exact format:
{{
  "message": "Your conversational response here",
  "suggestions": [
    {{
      "id": 42,
      "item_name": "Grilled Chicken",
      "dining_hall": "Observatory Hill Dining Room",
      "station": "Grill",
      "calories": 280,
      "protein": 35,
      "action": "add",
      "reason": "High protein, fits your remaining macros"
    }}
  ]
}}
If not suggesting specific items, omit the "suggestions" field. \
Always respond with valid JSON containing at least a "message" field."""

SYSTEM_PROMPT_USER = """\
USER GOALS: {calorie_goal} cal | {protein_goal}g protein | {carbs_goal}g carbs | {fat_goal}g fat
DIETARY PREFERENCES: {dietary_prefs}

TODAY'S PLAN SO FAR:
  Already consumed: {consumed_cal} cal, {consumed_protein}g protein, \
{consumed_carbs}g carbs, {consumed_fat}g fat
  Remaining: {remaining_cal} cal, {remaining_protein}g protein, \
{remaining_carbs}g carbs, {remaining_fat}g fat
  Items added: {items_added}"""


UNKNOWN_ALLERGEN_NAME = 'Information Not Available'


def _num(value, digits=1):
    """A nutrition value as a short number, or '?' when the menu does not give it."""
    if value is None:
        return '?'
    return f"{round(float(value), digits):g}"


def _menu_item_line(item, station_name):
    """One compact line for an item: id|name|station|cal|pro|carb|fat|vegan|vegetarian|gf|allergens."""
    try:
        n = item.nutrition_info
    except Exception:
        n = None
    if n is None or n.calories is None:
        # No calorie data: every figure is unknown, never zero.
        cal = pro = carb = fat = '?'
    else:
        cal = _num(n.calories, 0)
        pro = _num(n.protein)
        carb = _num(n.total_carbohydrates)
        fat = _num(n.total_fat)

    names = sorted(a.name for a in item.allergens.all())
    if UNKNOWN_ALLERGEN_NAME in names:
        allergens = 'allergens unknown'
        gluten_free = '?'
    else:
        allergens = ', '.join(names) if names else 'none listed'
        gluten_free = int(not item.is_gluten)

    return (
        f"{item.id}|{item.item_name}|{station_name}|{cal}|{pro}|{carb}|{fat}"
        f"|{int(item.is_vegan)}|{int(item.is_vegetarian)}|{gluten_free}|{allergens}"
    )


def _get_menu_context(today):
    """Return today's menu items, one compact line each, under a heading per location and period.

    Periods that have already ended are left out.
    """
    et = zoneinfo.ZoneInfo('America/New_York')
    now_et = datetime.now(et).time()
    lines = []
    days = Day.objects.filter(date=today).select_related('dining_hall').order_by('dining_hall__id')
    for day in days:
        hall = day.dining_hall
        location = hall.display_name or hall.name
        periods = day.periods.prefetch_related(
            'stations__menu_items__nutrition_info',
            'stations__menu_items__allergens',
        ).order_by('start_time')
        for period in periods:
            # A period whose end is not after its start runs to or past midnight.
            if period.start_time < period.end_time <= now_et:
                continue
            item_lines = [
                _menu_item_line(item, station.name)
                for station in period.stations.all()
                for item in station.menu_items.all()
            ]
            if item_lines:
                lines.append(f"## {location} | {period.name}")
                lines.extend(item_lines)
    return '\n'.join(lines)


def _get_daily_plan_context(user, today):
    """Return the user's daily nutrition totals and item names for today."""
    try:
        days_since_sunday = (today.weekday() + 1) % 7
        sunday = today - timedelta(days=days_since_sunday)
        plan = Plan.objects.get(user=user, week_start_date=sunday)
        daily = DailyMealPlan.objects.get(plan=plan, date=today)
        items = list(daily.meal_items.values_list('menu_item_name', flat=True))
        return {
            'consumed_cal': daily.total_calories,
            'consumed_protein': float(daily.total_protein),
            'consumed_carbs': float(daily.total_carbs),
            'consumed_fat': float(daily.total_fat),
            'items': items,
        }
    except (Plan.DoesNotExist, DailyMealPlan.DoesNotExist):
        return {
            'consumed_cal': 0, 'consumed_protein': 0.0,
            'consumed_carbs': 0.0, 'consumed_fat': 0.0,
            'items': [],
        }


def _build_system_prompt(user, today):
    """Return a list of system content blocks for the Messages API.

    Block 1: static instructions + menu data (cached across users for the same time window)
    Block 2: per-user goals and plan context (not cached)
    """
    profile = user.profile
    menu_data = _get_menu_context(today)
    plan_ctx = _get_daily_plan_context(user, today)

    calorie_goal = profile.default_calorie_goal or 2000
    protein_goal = profile.default_protein_goal or 50
    carbs_goal = profile.default_carbs_goal or 250
    fat_goal = profile.default_fat_goal or 65

    dietary_prefs = []
    if profile.is_vegan:
        dietary_prefs.append('Vegan')
    if profile.is_vegetarian:
        dietary_prefs.append('Vegetarian')
    if profile.is_gluten_free:
        dietary_prefs.append('Gluten-free')

    remaining_cal = max(0, calorie_goal - plan_ctx['consumed_cal'])
    remaining_protein = max(0.0, protein_goal - plan_ctx['consumed_protein'])
    remaining_carbs = max(0.0, carbs_goal - plan_ctx['consumed_carbs'])
    remaining_fat = max(0.0, fat_goal - plan_ctx['consumed_fat'])

    static_text = SYSTEM_PROMPT_STATIC.format(
        date=today.strftime('%A, %B %d, %Y'),
        menu_data=menu_data,
    )

    user_text = SYSTEM_PROMPT_USER.format(
        calorie_goal=calorie_goal,
        protein_goal=protein_goal,
        carbs_goal=carbs_goal,
        fat_goal=fat_goal,
        dietary_prefs=', '.join(dietary_prefs) if dietary_prefs else 'None specified',
        consumed_cal=plan_ctx['consumed_cal'],
        consumed_protein=round(plan_ctx['consumed_protein'], 1),
        consumed_carbs=round(plan_ctx['consumed_carbs'], 1),
        consumed_fat=round(plan_ctx['consumed_fat'], 1),
        remaining_cal=remaining_cal,
        remaining_protein=round(remaining_protein, 1),
        remaining_carbs=round(remaining_carbs, 1),
        remaining_fat=round(remaining_fat, 1),
        items_added=', '.join(plan_ctx['items']) if plan_ctx['items'] else 'None yet',
    )

    return [
        {
            "type": "text",
            "text": static_text,
            "cache_control": {"type": "ephemeral"},
        },
        {
            "type": "text",
            "text": user_text,
        },
    ]


def _parse_ai_response(response_text):
    """
    Parse Claude's response text into (message, suggestions).
    Falls back gracefully if response is not valid JSON.
    """
    # Strip markdown code fences if present
    text = re.sub(r'^```(?:json)?\s*', '', response_text.strip(), flags=re.IGNORECASE)
    text = re.sub(r'\s*```$', '', text)

    try:
        data = json.loads(text)
        return data.get('message', response_text), data.get('suggestions')
    except json.JSONDecodeError:
        # Try to extract JSON object from surrounding text
        match = re.search(r'\{.*\}', text, re.DOTALL)
        if match:
            try:
                data = json.loads(match.group())
                return data.get('message', response_text), data.get('suggestions')
            except json.JSONDecodeError:
                pass
    return response_text, None


class ChatView(APIView):
    permission_classes = [IsAuthenticated]

    def post(self, request):
        user = request.user
        profile = user.profile
        user_message_raw = request.data.get('message', '')
        if not isinstance(user_message_raw, str):
            return Response({'error': 'message must be a string'}, status=status.HTTP_400_BAD_REQUEST)
        user_message = user_message_raw.strip()

        if not user_message:
            return Response({'error': 'message is required'}, status=status.HTTP_400_BAD_REQUEST)

        # Usage enforcement: block if 0 usages and not premium
        if not profile.premium_member and not profile.has_ai_usage_remaining():
            return Response({'error': 'usage_limit_reached'}, status=status.HTTP_402_PAYMENT_REQUIRED)

        # No key configured: answer with a handled error instead of crashing.
        if not settings.ANTHROPIC_API_KEY:
            return Response(
                {'error': 'CavBot is not configured on this server: ANTHROPIC_API_KEY is not set.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        today = date_type.today()
        system_prompt = _build_system_prompt(user, today)

        # Get or create session and load last 10 messages as conversation history
        session, _ = ChatSession.objects.get_or_create(user=user)
        recent = session.messages.order_by('-timestamp')[:10]
        history = [
            {'role': msg.role, 'content': msg.content}
            for msg in reversed(list(recent))
        ]
        history.append({'role': 'user', 'content': user_message})

        # Call Claude (model set by CAVBOT_MODEL, a Haiku-tier model by default)
        client = anthropic.Anthropic(api_key=settings.ANTHROPIC_API_KEY)
        try:
            ai_response = client.messages.create(
                model=settings.CAVBOT_MODEL,
                # Thinking is on by default on current models and counts
                # toward this limit, so leave room for it plus the answer.
                max_tokens=16000,
                system=system_prompt,
                messages=history,
            )
        except anthropic.AuthenticationError:
            logger.exception("CavBot: the Anthropic API rejected the configured key")
            return Response(
                {'error': 'CavBot is not configured correctly on this server: the AI service rejected its API key.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )
        except anthropic.APIError as e:
            logger.exception("CavBot: Anthropic API call failed")
            error = {'error': 'AI service temporarily unavailable. Please try again.'}
            if settings.DEBUG:
                error['debug_type'] = type(e).__name__
                error['debug_msg'] = str(e)
            return Response(error, status=status.HTTP_503_SERVICE_UNAVAILABLE)

        if ai_response.stop_reason == 'refusal':
            return Response(
                {'error': 'CavBot could not answer that request. Try asking about today\'s menus or your nutrition goals.'},
                status=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        # A response can start with thinking blocks, so read text blocks by type.
        response_text = ''.join(
            block.text for block in ai_response.content if block.type == 'text'
        )
        if not response_text.strip():
            logger.error("CavBot: response had no text (stop_reason=%s)", ai_response.stop_reason)
            return Response(
                {'error': 'AI service returned an empty answer. Please try again.'},
                status=status.HTTP_503_SERVICE_UNAVAILABLE,
            )

        # Parse response
        ai_message, suggestions = _parse_ai_response(response_text)

        # Persist both messages and decrement usage atomically
        with transaction.atomic():
            if not profile.premium_member:
                profile.decrement_ai_usage()
            ChatMessage.objects.create(session=session, role='user', content=user_message)
            ChatMessage.objects.create(
                session=session,
                role='assistant',
                content=ai_message,
                suggestions_json=suggestions,
            )

        result = {'message': ai_message}
        if suggestions:
            result['suggestions'] = suggestions
        return Response(result, status=status.HTTP_200_OK)


class HistoryView(APIView):
    permission_classes = [IsAuthenticated]

    def get(self, request):
        """Return the user's full chat history."""
        try:
            session = ChatSession.objects.get(user=request.user)
        except ChatSession.DoesNotExist:
            return Response([], status=status.HTTP_200_OK)

        messages = session.messages.all()
        data = [
            {
                'id': msg.pk,
                'role': msg.role,
                'content': msg.content,
                'suggestions': msg.suggestions_json,
                'timestamp': msg.timestamp.isoformat(),
            }
            for msg in messages
        ]
        return Response(data, status=status.HTTP_200_OK)

    def delete(self, request):
        """Clear the user's chat history."""
        try:
            session = ChatSession.objects.get(user=request.user)
            session.messages.all().delete()
        except ChatSession.DoesNotExist:
            pass
        return Response(status=status.HTTP_204_NO_CONTENT)
