from django.test import TestCase
from django.contrib.auth.models import User
from plans.models import Plan, DailyMealPlan, MealItem
from decimal import Decimal
import datetime
from rest_framework.test import APIClient
from rest_framework.authtoken.models import Token

class MealItemNutritionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='testuser', password='pass')
        self.plan = Plan.objects.create(
            user=self.user,
            week_start_date=datetime.date(2026, 3, 1),
        )
        self.daily = DailyMealPlan.objects.create(
            plan=self.plan,
            date=datetime.date(2026, 3, 3),
        )

    def test_meal_item_stores_extended_nutrients(self):
        item = MealItem.objects.create(
            daily_plan=self.daily,
            meal_type='lunch',
            menu_item_id=1,
            menu_item_name='Test Food',
            servings=Decimal('2.00'),
            calories_per_serving=200,
            protein_per_serving=Decimal('10.00'),
            carbs_per_serving=Decimal('30.00'),
            fat_per_serving=Decimal('5.00'),
            fiber_per_serving=Decimal('3.00'),
            sodium_per_serving=Decimal('400.00'),
            sugar_per_serving=Decimal('8.00'),
            cholesterol_per_serving=Decimal('15.00'),
            saturated_fat_per_serving=Decimal('2.00'),
            trans_fat_per_serving=Decimal('0.00'),
        )
        self.assertEqual(item.total_fiber, Decimal('6.00'))
        self.assertEqual(item.total_sodium, Decimal('800.00'))
        self.assertEqual(item.total_sugar, Decimal('16.00'))
        self.assertEqual(item.total_cholesterol, Decimal('30.00'))
        self.assertEqual(item.total_saturated_fat, Decimal('4.00'))
        self.assertEqual(item.total_trans_fat, Decimal('0.00'))

    def test_meal_item_handles_null_nutrients(self):
        """Null per-serving values should produce 0.00 totals"""
        item = MealItem.objects.create(
            daily_plan=self.daily,
            meal_type='breakfast',
            menu_item_id=2,
            menu_item_name='Plain Food',
            servings=Decimal('1.00'),
            calories_per_serving=100,
            # All extended nutrients omitted (None)
        )
        self.assertEqual(item.total_fiber, Decimal('0.00'))
        self.assertEqual(item.total_sodium, Decimal('0.00'))
        self.assertEqual(item.total_sugar, Decimal('0.00'))
        self.assertEqual(item.total_cholesterol, Decimal('0.00'))
        self.assertEqual(item.total_saturated_fat, Decimal('0.00'))
        self.assertEqual(item.total_trans_fat, Decimal('0.00'))


class DailyMealPlanNutritionTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='user2', password='pass')
        self.plan = Plan.objects.create(
            user=self.user,
            week_start_date=datetime.date(2026, 3, 1),
        )
        self.daily = DailyMealPlan.objects.create(
            plan=self.plan,
            date=datetime.date(2026, 3, 3),
        )

    def test_daily_plan_aggregates_extended_nutrients(self):
        MealItem.objects.create(
            daily_plan=self.daily,
            meal_type='lunch',
            menu_item_id=1,
            menu_item_name='Food A',
            servings=Decimal('1.00'),
            calories_per_serving=300,
            fiber_per_serving=Decimal('4.00'),
            sodium_per_serving=Decimal('500.00'),
        )
        MealItem.objects.create(
            daily_plan=self.daily,
            meal_type='dinner',
            menu_item_id=2,
            menu_item_name='Food B',
            servings=Decimal('1.00'),
            calories_per_serving=200,
            fiber_per_serving=Decimal('2.00'),
            sodium_per_serving=Decimal('300.00'),
        )
        self.daily.refresh_from_db()
        self.assertEqual(self.daily.total_fiber, Decimal('6.00'))
        self.assertEqual(self.daily.total_sodium, Decimal('800.00'))


class PlanFiberSodiumGoalsTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='user3', password='pass')

    def test_plan_has_fiber_and_sodium_goals(self):
        plan = Plan.objects.create(
            user=self.user,
            week_start_date=datetime.date(2026, 3, 1),
            daily_fiber_goal=25,
            daily_sodium_goal=2300,
        )
        self.assertEqual(plan.daily_fiber_goal, 25)
        self.assertEqual(plan.daily_sodium_goal, 2300)


class PlanHistoryEndpointTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='historyuser', password='pass')
        self.client = APIClient()
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        # The endpoint returns a rolling window ending today, so the fixture
        # dates must be relative to today.
        today = datetime.date.today()
        self.first_day = today - datetime.timedelta(days=2)
        self.second_day = today - datetime.timedelta(days=1)

        plan = Plan.objects.create(
            user=self.user,
            week_start_date=self.first_day,
        )
        DailyMealPlan.objects.create(
            plan=plan,
            date=self.first_day,
            total_calories=1800,
        )
        DailyMealPlan.objects.create(
            plan=plan,
            date=self.second_day,
            total_calories=2100,
        )

    def test_history_returns_daily_totals(self):
        response = self.client.get('/api/plan/history/', {'days': 30})
        self.assertEqual(response.status_code, 200)
        self.assertIn('history', response.data)
        dates = [entry['date'] for entry in response.data['history']]
        self.assertIn(self.first_day.isoformat(), dates)
        self.assertIn(self.second_day.isoformat(), dates)

    def test_history_requires_authentication(self):
        self.client.credentials()  # Remove auth
        response = self.client.get('/api/plan/history/')
        self.assertEqual(response.status_code, 401)


class AddMealItemNutritionTest(TestCase):
    def setUp(self):
        from api.models import MenuItem, NutritionInfo, DiningHall, Day, Period, Station
        self.user = User.objects.create_user(username='adduser', password='pass')
        self.client = APIClient()
        token, _ = Token.objects.get_or_create(user=self.user)
        self.client.credentials(HTTP_AUTHORIZATION=f'Token {token.key}')

        # Build minimum dining hall chain
        hall = DiningHall.objects.create(name='ohill', scrape_url='http://test.com')
        day = Day.objects.create(
            date=datetime.date(2026, 3, 3),
            day_name='Tuesday',
            open_time=datetime.time(7, 0),
            close_time=datetime.time(21, 0),
            dining_hall=hall,
        )
        period = Period.objects.create(
            name='Lunch', vendor_id='1',
            start_time=datetime.time(11, 0), end_time=datetime.time(14, 0), day=day
        )
        station = Station.objects.create(name='Grill', number='1', period=period)
        self.station = station
        self.menu_item = MenuItem.objects.create(
            station=station, item_name='Test Burger',
            is_vegan=False, is_vegetarian=False
        )
        NutritionInfo.objects.create(
            menu_item=self.menu_item,
            calories=Decimal('500'),
            protein=Decimal('30'),
            total_carbohydrates=Decimal('40'),
            total_fat=Decimal('20'),
            dietary_fiber=Decimal('5'),
            sodium=Decimal('800'),
            total_sugars=Decimal('6'),
            cholesterol=Decimal('70'),
            saturated_fat=Decimal('8'),
            trans_fat=Decimal('0'),
        )

    def test_add_item_populates_extended_nutrients(self):
        response = self.client.post('/api/plan/add-item/', {
            'date': '2026-03-03',
            'menu_item_id': self.menu_item.id,
            'meal_type': 'lunch',
            'servings': 1,
        }, format='json')
        self.assertEqual(response.status_code, 201)
        self.assertEqual(float(response.data['total_fiber']), 5.0)
        self.assertEqual(float(response.data['total_sodium']), 800.0)
        self.assertEqual(float(response.data['total_sugar']), 6.0)
        self.assertEqual(float(response.data['total_cholesterol']), 70.0)
        self.assertEqual(float(response.data['total_saturated_fat']), 8.0)
        self.assertEqual(float(response.data['total_trans_fat']), 0.0)

    def test_add_item_rounds_calories_to_nearest_whole_number(self):
        from api.models import NutritionInfo
        for menu_calories, expected in (('245.71', 246), ('245.50', 246), ('245.49', 245)):
            NutritionInfo.objects.filter(menu_item=self.menu_item).update(
                calories=Decimal(menu_calories)
            )
            response = self.client.post('/api/plan/add-item/', {
                'date': '2026-03-03',
                'menu_item_id': self.menu_item.id,
                'meal_type': 'lunch',
                'servings': 1,
            }, format='json')
            self.assertEqual(response.status_code, 201)
            self.assertEqual(response.data['calories_per_serving'], expected)

    def _add(self, menu_item, servings=1):
        return self.client.post('/api/plan/add-item/', {
            'date': '2026-03-03',
            'menu_item_id': menu_item.id,
            'meal_type': 'lunch',
            'servings': servings,
        }, format='json')

    def test_add_item_without_nutrition_row_is_rejected(self):
        from api.models import MenuItem
        bare = MenuItem.objects.create(station=self.station, item_name='Daily Special')
        response = self._add(bare)
        self.assertEqual(response.status_code, 400)
        self.assertIn('Nutrition information is not available', response.data['error'])
        self.assertFalse(MealItem.objects.exists())
        self.assertFalse(Plan.objects.exists())

    def test_add_item_with_null_calories_is_rejected(self):
        from api.models import MenuItem, NutritionInfo
        item = MenuItem.objects.create(station=self.station, item_name='Mystery Soup')
        NutritionInfo.objects.create(menu_item=item, calories=None)
        response = self._add(item)
        self.assertEqual(response.status_code, 400)
        self.assertFalse(MealItem.objects.exists())

    def test_add_item_with_zero_calories_is_accepted(self):
        from api.models import MenuItem, NutritionInfo
        item = MenuItem.objects.create(station=self.station, item_name='Water')
        NutritionInfo.objects.create(menu_item=item, calories=Decimal('0'))
        response = self._add(item)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['total_calories'], 0)

    def test_add_item_keeps_a_long_location_key(self):
        from api.models import DiningHall
        key = 'the-castle-late-night-grill-and-market-at-bonnycastle-house'
        DiningHall.objects.filter(name='ohill').update(name=key)
        response = self._add(self.menu_item)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['dining_hall'], key)

    def test_add_item_returns_the_location_display_name(self):
        from api.models import DiningHall
        DiningHall.objects.filter(name='ohill').update(display_name='Observatory Hill Dining Room')
        response = self._add(self.menu_item)
        self.assertEqual(response.status_code, 201)
        self.assertEqual(response.data['dining_hall'], 'ohill')
        self.assertEqual(response.data['dining_hall_name'], 'Observatory Hill Dining Room')


class MealItemTotalCaloriesTest(TestCase):
    def setUp(self):
        user = User.objects.create_user(username='rounduser', password='pass')
        plan = Plan.get_or_create_for_week(user, datetime.date(2026, 3, 3))
        self.daily = plan.get_or_create_daily_plan(datetime.date(2026, 3, 3))

    def _total(self, calories, servings):
        item = MealItem.objects.create(
            daily_plan=self.daily, meal_type='lunch', menu_item_id=1,
            menu_item_name='Test', servings=servings, calories_per_serving=calories,
        )
        return item.total_calories

    def test_total_calories_round_to_nearest_whole_number(self):
        # 245 x 1.5 = 367.5 and 333 x 0.5 = 166.5 round up; 101 x 0.25 = 25.25 rounds down.
        self.assertEqual(self._total(245, Decimal('1.5')), 368)
        self.assertEqual(self._total(333, Decimal('0.5')), 167)
        self.assertEqual(self._total(101, Decimal('0.25')), 25)
        self.assertEqual(self._total(250, Decimal('2')), 500)
