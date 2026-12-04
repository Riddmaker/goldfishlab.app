"""B-14: decks read from photos a month: free 3, Koi 10, Kraken 20; a guest
still none. Each run is many image calls, so the allowance stays modest.
"""
from django.db import migrations

PHOTO_IMPORTS_PER_MONTH = {"free": 3, "koi": 10, "kraken": 20, "guest": 0}
BEFORE = {"free": 5, "koi": 20, "kraken": 20, "guest": 0}


def _set(allowance):
    def apply(apps, schema_editor):
        Plan = apps.get_model("billing", "Plan")
        for slug, number in allowance.items():
            Plan.objects.filter(slug=slug).update(max_photo_imports_per_month=number)
    return apply


class Migration(migrations.Migration):

    dependencies = [
        ("billing", "0013_plan_photo_imports"),
    ]

    operations = [
        migrations.RunPython(_set(PHOTO_IMPORTS_PER_MONTH), _set(BEFORE)),
    ]
