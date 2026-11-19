from django.db import migrations


def seed_model_purposes(apps, schema_editor):
    Vehicle = apps.get_model("fleet", "Vehicle")
    Setting = apps.get_model("fleet", "Setting")
    alias = schema_editor.connection.alias
    vehicles = Vehicle.objects.using(alias)
    purposes = {}
    names = {}
    for model, purpose in vehicles.values_list("model", "purpose_of_use").distinct():
        key = model.casefold()
        names.setdefault(key, set()).add(model)
        if purpose:
            purposes.setdefault(key, set()).add(purpose)
    mapping = {key: next(iter(values)) for key, values in purposes.items() if len(values) == 1}
    _, created = Setting.objects.using(alias).get_or_create(key="vehicle_model_purposes", defaults={"value": mapping})
    if created:
        for key, purpose in mapping.items():
            vehicles.filter(model__in=names[key]).exclude(purpose_of_use=purpose).update(purpose_of_use=purpose)


class Migration(migrations.Migration):
    dependencies = [("fleet", "0011_vehicle_purpose_of_use")]
    operations = [migrations.RunPython(seed_model_purposes, migrations.RunPython.noop)]
