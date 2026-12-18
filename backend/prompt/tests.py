import json
from unittest.mock import patch, MagicMock
from django.test import TestCase, override_settings
from django.contrib.auth.models import User
from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token
import datetime
from decimal import Decimal
from api.models import Allergen, Day, DiningHall, MenuItem, NutritionInfo, Period, Station
from .models import ChatSession, ChatMessage
from .views import _get_menu_context


class ChatSessionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='chatuser', password='pass')

    def test_get_or_create_session_creates_new(self):
        session, created = ChatSession.objects.get_or_create(user=self.user)
        self.assertTrue(created)
        self.assertEqual(session.user, self.user)

    def test_get_or_create_session_returns_existing(self):
        session1, _ = ChatSession.objects.get_or_create(user=self.user)
        session2, created = ChatSession.objects.get_or_create(user=self.user)
        self.assertFalse(created)
        self.assertEqual(session1.pk, session2.pk)


class ChatMessageTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='msguser', password='pass')
        self.session, _ = ChatSession.objects.get_or_create(user=self.user)

    def test_create_user_message(self):
        msg = ChatMessage.objects.create(
            session=self.session,
            role='user',
            content='What should I eat for lunch?'
        )
        self.assertEqual(msg.role, 'user')
        self.assertIsNone(msg.suggestions_json)

    def test_create_assistant_message_with_suggestions(self):
        suggestions = [{'id': 1, 'item_name': 'Grilled Chicken', 'action': 'add'}]
        msg = ChatMessage.objects.create(
            session=self.session,
            role='assistant',
            content='Try the grilled chicken!',
            suggestions_json=suggestions
        )
        self.assertEqual(msg.role, 'assistant')
        self.assertEqual(len(msg.suggestions_json), 1)

    def test_messages_ordered_by_timestamp(self):
        ChatMessage.objects.create(session=self.session, role='user', content='first')
        ChatMessage.objects.create(session=self.session, role='assistant', content='second')
        msgs = list(ChatMessage.objects.filter(session=self.session))
        self.assertEqual(msgs[0].content, 'first')
        self.assertEqual(msgs[1].content, 'second')


@override_settings(ANTHROPIC_API_KEY='test-key')
class ChatViewTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='viewuser', password='pass')
        self.token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')
        self.url = '/api/prompt/chat/'

    def test_requires_authentication(self):
        unauth_client = APIClient()
        response = unauth_client.post(self.url, {'message': 'hello'}, format='json')
        self.assertEqual(response.status_code, 401)

    def test_returns_402_when_no_usages_remain(self):
        self.user.profile.remaining_ai_usages = 0
        self.user.profile.save()
        response = self.client.post(self.url, {'message': 'hello'}, format='json')
        self.assertEqual(response.status_code, 402)
        self.assertEqual(response.data['error'], 'usage_limit_reached')

    @override_settings(ANTHROPIC_API_KEY='')
    def test_returns_503_when_api_key_missing(self):
        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            response = self.client.post(self.url, {'message': 'hello'}, format='json')
        self.assertEqual(response.status_code, 503)
        self.assertIn('ANTHROPIC_API_KEY', response.data['error'])
        mock_anthropic.assert_not_called()
        self.assertFalse(ChatMessage.objects.exists())

    def test_reads_text_after_thinking_block_and_uses_configured_model(self):
        mock_response = MagicMock()
        mock_response.content = [
            MagicMock(type='thinking', thinking=''),
            MagicMock(type='text', text='{"message": "Try the soup!"}'),
        ]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic, \
                override_settings(CAVBOT_MODEL='test-model'):
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            response = self.client.post(self.url, {'message': 'hello'}, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.data['message'], 'Try the soup!')
        self.assertEqual(mock_client.messages.create.call_args.kwargs['model'], 'test-model')

    def test_premium_user_bypasses_usage_limit(self):
        self.user.profile.remaining_ai_usages = 0
        self.user.profile.premium_member = True
        self.user.profile.save()

        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text='{"message": "Hi there!"}')]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            response = self.client.post(self.url, {'message': 'hello'}, format='json')

        self.assertEqual(response.status_code, 200)

    def test_successful_chat_returns_message(self):
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text='{"message": "Try the grilled chicken!"}')]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            response = self.client.post(self.url, {'message': 'What should I eat?'}, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertIn('message', response.data)
        self.assertEqual(response.data['message'], 'Try the grilled chicken!')

    def test_successful_chat_saves_messages_to_db(self):
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text='{"message": "Hello!"}')]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            self.client.post(self.url, {'message': 'Hello'}, format='json')

        session = ChatSession.objects.get(user=self.user)
        messages = session.messages.all()
        self.assertEqual(messages.count(), 2)
        self.assertEqual(messages[0].role, 'user')
        self.assertEqual(messages[1].role, 'assistant')

    def test_successful_chat_decrements_usage(self):
        initial_usages = self.user.profile.remaining_ai_usages
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text='{"message": "Hello!"}')]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            self.client.post(self.url, {'message': 'Hello'}, format='json')

        self.user.profile.refresh_from_db()
        self.assertEqual(self.user.profile.remaining_ai_usages, initial_usages - 1)

    def test_response_includes_suggestions_when_present(self):
        ai_json = json.dumps({
            "message": "Try this!",
            "suggestions": [
                {"id": 1, "item_name": "Grilled Chicken", "dining_hall": "OHill",
                 "station": "Grill", "calories": 280, "protein": 35, "action": "add",
                 "reason": "High protein"}
            ]
        })
        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text=ai_json)]

        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            response = self.client.post(self.url, {'message': 'Protein suggestions?'}, format='json')

        self.assertEqual(response.status_code, 200)
        self.assertIn('suggestions', response.data)
        self.assertEqual(len(response.data['suggestions']), 1)


class HistoryViewTest(TestCase):
    def setUp(self):
        self.client = APIClient()
        self.user = User.objects.create_user(username='histuser', password='pass')
        self.token = Token.objects.create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {self.token.key}')
        self.url = '/api/prompt/history/'
        # Seed some messages
        session = ChatSession.objects.create(user=self.user)
        ChatMessage.objects.create(session=session, role='user', content='Hello')
        ChatMessage.objects.create(session=session, role='assistant', content='Hi there!')

    def test_get_history_requires_auth(self):
        unauth = APIClient()
        self.assertEqual(unauth.get(self.url).status_code, 401)

    def test_get_history_returns_messages(self):
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 2)

    def test_get_history_shape(self):
        response = self.client.get(self.url)
        msg = response.data[0]
        self.assertIn('role', msg)
        self.assertIn('content', msg)
        self.assertIn('timestamp', msg)

    def test_get_history_returns_empty_for_new_user(self):
        new_user = User.objects.create_user(username='newuser2', password='pass')
        token = Token.objects.create(user=new_user)
        new_client = APIClient()
        new_client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')
        response = new_client.get(self.url)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.data), 0)

    def test_delete_history_clears_messages(self):
        response = self.client.delete(self.url)
        self.assertEqual(response.status_code, 204)
        session = ChatSession.objects.get(user=self.user)
        self.assertEqual(session.messages.count(), 0)

    def test_delete_history_requires_auth(self):
        unauth = APIClient()
        self.assertEqual(unauth.delete(self.url).status_code, 401)


def _make_period(hall, name='Lunch', start=datetime.time(0, 0), end=datetime.time(23, 59, 59)):
    """A period for today at this location; by default it is still running at any test time."""
    today = datetime.date.today()
    day, _ = Day.objects.get_or_create(
        date=today, dining_hall=hall,
        defaults={'day_name': 'Today', 'open_time': datetime.time(0, 0), 'close_time': datetime.time(23, 59)},
    )
    return Period.objects.create(name=name, vendor_id='1', start_time=start, end_time=end, day=day)


class MenuContextTest(TestCase):
    def setUp(self):
        self.today = datetime.date.today()
        self.hall = DiningHall.objects.create(
            name='ohill', display_name='Observatory Hill Dining Room',
            kind='dining_hall', has_menu=True, scrape_url='http://test.com',
        )
        self.period = _make_period(self.hall)
        self.station = Station.objects.create(name='Grill', number='1', period=self.period)

    def _item(self, name, allergens=(), calories='unset', **flags):
        item = MenuItem.objects.create(station=self.station, item_name=name, **flags)
        for allergen in allergens:
            item.allergens.add(Allergen.objects.get_or_create(name=allergen)[0])
        if calories != 'unset':
            NutritionInfo.objects.create(
                menu_item=item, calories=calories,
                protein=None if calories is None else Decimal('35'),
                total_carbohydrates=None if calories is None else Decimal('2.5'),
                total_fat=None if calories is None else Decimal('12.04'),
            )
        return item

    def _line(self, item):
        prefix = f"{item.id}|"
        return next(l for l in _get_menu_context(self.today).split('\n') if l.startswith(prefix))

    def test_item_line_carries_nutrition_and_allergen_names(self):
        item = self._item('Grilled Chicken', allergens=('Wheat', 'Soy'), calories=Decimal('280.4'),
                          is_gluten=True)
        self.assertEqual(
            self._line(item),
            f"{item.id}|Grilled Chicken|Grill|280|35|2.5|12|0|0|0|Soy, Wheat",
        )

    def test_item_with_no_allergens_says_none_listed(self):
        item = self._item('Steamed Rice', calories=Decimal('200'), is_vegan=True, is_vegetarian=True)
        self.assertEqual(self._line(item), f"{item.id}|Steamed Rice|Grill|200|35|2.5|12|1|1|1|none listed")

    def test_information_not_available_becomes_allergens_unknown(self):
        item = self._item('Daily Special', allergens=('Information Not Available',), calories=Decimal('300'))
        line = self._line(item)
        self.assertTrue(line.endswith('|0|0|?|allergens unknown'), line)
        self.assertNotIn('Information Not Available', line)

    def test_item_without_nutrition_row_is_unknown_not_zero(self):
        item = self._item('House Blend Coffee')
        self.assertEqual(self._line(item), f"{item.id}|House Blend Coffee|Grill|?|?|?|?|0|0|1|none listed")

    def test_item_with_null_calories_is_unknown_not_zero(self):
        item = self._item('Mystery Soup', calories=None)
        self.assertEqual(self._line(item), f"{item.id}|Mystery Soup|Grill|?|?|?|?|0|0|1|none listed")

    def test_real_zero_calories_stays_zero(self):
        item = self._item('Water', calories=Decimal('0'))
        self.assertTrue(self._line(item).startswith(f"{item.id}|Water|Grill|0|"))

    def test_items_are_grouped_under_location_display_name_and_period(self):
        self._item('Grilled Chicken', calories=Decimal('280'))
        cafe = DiningHall.objects.create(name='cafe-mcleod-daily-dose', scrape_url='http://test.com')
        cafe_station = Station.objects.create(
            name='Espresso', number='2', period=_make_period(cafe, name='All Day'))
        MenuItem.objects.create(station=cafe_station, item_name='Latte')

        lines = _get_menu_context(self.today).split('\n')
        self.assertEqual(lines[0], '## Observatory Hill Dining Room | Lunch')
        # A location with no display name falls back to its key.
        self.assertIn('## cafe-mcleod-daily-dose | All Day', lines)
        self.assertEqual(sum(1 for l in lines if l.startswith('## ')), 2)
        # The location and period are in the heading, not repeated on each item line.
        self.assertEqual(len(lines), 4)
        self.assertNotIn('ohill', '\n'.join(lines))

    def test_ended_and_empty_periods_are_left_out(self):
        ended = _make_period(self.hall, name='Breakfast', end=datetime.time(0, 0, 1))
        MenuItem.objects.create(
            station=Station.objects.create(name='Eggs', number='3', period=ended), item_name='Omelet')
        context = _get_menu_context(self.today)
        self.assertNotIn('Omelet', context)
        self.assertNotIn('Breakfast', context)
        # The Lunch period has a station but no items, so it gets no heading either.
        self.assertEqual(context, '')

    def test_period_running_past_midnight_is_kept(self):
        late = _make_period(self.hall, name='Late Night', start=datetime.time(21, 0), end=datetime.time(0, 0))
        MenuItem.objects.create(
            station=Station.objects.create(name='Fryer', number='4', period=late), item_name='Fries')
        self.assertIn('## Observatory Hill Dining Room | Late Night', _get_menu_context(self.today))


@override_settings(ANTHROPIC_API_KEY='test-key')
class ChatViewMenuPromptTest(TestCase):
    def test_system_prompt_sent_to_the_mocked_client_carries_the_menu_context(self):
        user = User.objects.create_user(username='promptuser', password='pass')
        client = APIClient()
        client.credentials(HTTP_AUTHORIZATION=f'Token {Token.objects.create(user=user).key}')
        hall = DiningHall.objects.create(
            name='ohill', display_name='Observatory Hill Dining Room', scrape_url='http://test.com')
        station = Station.objects.create(name='Grill', number='1', period=_make_period(hall))
        item = MenuItem.objects.create(station=station, item_name='Daily Special')
        item.allergens.add(Allergen.objects.create(name='Information Not Available'))

        mock_response = MagicMock()
        mock_response.content = [MagicMock(type='text', text='{"message": "Hi!"}')]
        with patch('prompt.views.anthropic.Anthropic') as mock_anthropic:
            mock_client = MagicMock()
            mock_anthropic.return_value = mock_client
            mock_client.messages.create.return_value = mock_response
            response = client.post('/api/prompt/chat/', {'message': 'hello'}, format='json')

        self.assertEqual(response.status_code, 200)
        system_text = mock_client.messages.create.call_args.kwargs['system'][0]['text']
        self.assertIn('## Observatory Hill Dining Room | Lunch', system_text)
        self.assertIn(f"{item.id}|Daily Special|Grill|?|?|?|?|0|0|?|allergens unknown", system_text)
        self.assertIn('nutrition unknown', system_text)
        self.assertIn('never include it in "suggestions"', system_text)
