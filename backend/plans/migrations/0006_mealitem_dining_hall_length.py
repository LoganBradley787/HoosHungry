from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('plans', '0005_add_fiber_sodium_goals_to_plan'),
    ]

    operations = [
        migrations.AlterField(
            model_name='mealitem',
            name='dining_hall',
            field=models.CharField(blank=True, max_length=100),
        ),
    ]
