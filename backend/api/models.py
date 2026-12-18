from django.db import models

# Create your models here.
class DiningHall(models.Model):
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

    # Short key: ohill, newcomb, runk for the halls, the site url key for every other location.
    name = models.CharField(max_length=200)
    scrape_url = models.URLField()
    display_name = models.CharField(max_length=200, default="")
    url_key = models.CharField(max_length=200, default="")
    kind = models.CharField(max_length=30, default="other", choices=KIND_CHOICES)
    address = models.CharField(max_length=300, blank=True, default="")
    description = models.TextField(blank=True, default="")
    has_menu = models.BooleanField(default=False)
    # Items are {"label": str, "url": str}, for places whose menu is only an external link or PDF.
    menu_links = models.JSONField(default=list, blank=True)
    sort_order = models.IntegerField(default=0)

    def __str__(self):
        return self.display_name or self.name

class Day(models.Model):
    date = models.DateField()
    day_name = models.CharField(max_length=20, default="")
    open_time = models.TimeField()
    close_time = models.TimeField()
    dining_hall = models.ForeignKey(DiningHall, on_delete=models.CASCADE, related_name="days")
    # A closed day keeps open_time and close_time at 00:00 with is_closed set.
    is_closed = models.BooleanField(default=False)
    is_24_hours = models.BooleanField(default=False)

    def __str__(self):
        return f"{self.date} ({self.open_time.strftime('%H:%M')} - {self.close_time.strftime('%H:%M')})"


class Period(models.Model):
    name = models.CharField(max_length=200)
    vendor_id = models.CharField(max_length=10) # something like 1423
    start_time = models.TimeField()
    end_time = models.TimeField()
    day = models.ForeignKey(Day, on_delete=models.CASCADE, related_name="periods")

    def __str__(self):
        return f"{self.name} ({self.start_time.strftime('%H:%M')} - {self.end_time.strftime('%H:%M')})"


class Station(models.Model):
    name = models.CharField(max_length=100)
    number = models.CharField(max_length=10) # something like 22683
    period = models.ForeignKey(Period, on_delete=models.CASCADE, related_name="stations")

    def __str__(self):
        return self.name


class Allergen(models.Model):
    name = models.CharField(max_length=50, unique=True)

    def __str__(self):
        return self.name
    
class MenuItem(models.Model):
    station = models.ForeignKey(Station, on_delete=models.CASCADE, related_name="menu_items")
    allergens = models.ManyToManyField(Allergen, related_name="menu_items", blank=True)
    is_gluten = models.BooleanField(default=False)
    is_vegan = models.BooleanField(default=False)
    is_vegetarian = models.BooleanField(default=False)
    item_name = models.CharField(max_length=200)
    item_description = models.TextField(blank=True, null=True)
    ingredients = models.TextField(blank=True, null=True)
    item_category = models.CharField(max_length=100, blank=True, null=True)

    def __str__(self):
        return self.item_name


class NutritionInfo(models.Model):
    calories = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    protein = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    total_carbohydrates = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    cholesterol = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    total_fat = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    trans_fat = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    saturated_fat = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    total_sugars = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    dietary_fiber = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    sodium = models.DecimalField(max_digits=8, decimal_places=2, blank=True, null=True)
    menu_item = models.OneToOneField(MenuItem, on_delete=models.CASCADE, related_name="nutrition_info")
    serving_size = models.CharField(max_length=100, blank=True, null=True)


    def __str__(self):
        fields = []
        if self.calories is not None:          fields.append(f"Calories: {self.calories}")
        if self.protein is not None:           fields.append(f"Protein: {self.protein}g")
        if self.total_carbohydrates is not None: fields.append(f"Carbs: {self.total_carbohydrates}g")
        if self.cholesterol is not None:        fields.append(f"Cholesterol: {self.cholesterol}mg")
        if self.total_fat is not None:         fields.append(f"Total Fat: {self.total_fat}g")
        if self.saturated_fat is not None:     fields.append(f"Saturated Fat: {self.saturated_fat}g")
        if self.trans_fat is not None:         fields.append(f"Trans Fat: {self.trans_fat}g")
        if self.total_sugars is not None:      fields.append(f"Sugars: {self.total_sugars}g")
        if self.dietary_fiber is not None:     fields.append(f"Fiber: {self.dietary_fiber}g")
        if self.sodium is not None:            fields.append(f"Sodium: {self.sodium}mg")
        return ", ".join(fields) if fields else "No nutrition info"
