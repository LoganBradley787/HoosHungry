from django.db import migrations, models

KIND_CHOICES = [
    ("dining_hall", "Dining hall"),
    ("cafe", "Cafe"),
    ("counter", "Counter"),
    ("brand", "Brand"),
    ("market", "Market"),
    ("convenience", "Convenience store"),
    ("food_truck", "Food truck"),
    ("other", "Other"),
]

HALLS = {
    "ohill": ("Observatory Hill Dining Room", "observatory-hill-dining-room", 0),
    "newcomb": ("Fresh Food Company", "fresh-food-company", 1),
    "runk": ("Runk", "runk", 2),
}


def fill_halls(apps, schema_editor):
    DiningHall = apps.get_model("api", "DiningHall")
    for key, (display_name, url_key, sort_order) in HALLS.items():
        DiningHall.objects.filter(name=key).update(
            display_name=display_name,
            url_key=url_key,
            kind="dining_hall",
            has_menu=True,
            sort_order=sort_order,
        )


class Migration(migrations.Migration):

    dependencies = [
        ("api", "0002_fix_nutrition_max_digits"),
    ]

    operations = [
        migrations.AddField("dininghall", "display_name", models.CharField(default="", max_length=200)),
        migrations.AddField("dininghall", "url_key", models.CharField(default="", max_length=200)),
        migrations.AddField("dininghall", "kind", models.CharField(choices=KIND_CHOICES, default="other", max_length=30)),
        migrations.AddField("dininghall", "address", models.CharField(blank=True, default="", max_length=300)),
        migrations.AddField("dininghall", "description", models.TextField(blank=True, default="")),
        migrations.AddField("dininghall", "has_menu", models.BooleanField(default=False)),
        migrations.AddField("dininghall", "menu_links", models.JSONField(blank=True, default=list)),
        migrations.AddField("dininghall", "sort_order", models.IntegerField(default=0)),
        migrations.AddField("day", "is_closed", models.BooleanField(default=False)),
        migrations.AddField("day", "is_24_hours", models.BooleanField(default=False)),
        migrations.RunPython(fill_halls, migrations.RunPython.noop),
    ]
