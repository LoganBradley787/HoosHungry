from django.db import migrations, models


class Migration(migrations.Migration):

    dependencies = [
        ('accounts', '0007_itemrating'),
    ]

    operations = [
        migrations.AlterField(
            model_name='itemrating',
            name='dining_hall',
            field=models.CharField(max_length=100),
        ),
    ]
