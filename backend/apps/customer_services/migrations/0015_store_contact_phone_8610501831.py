from django.db import migrations, models

OLD_NUMBER = "8072661435"
NEW_NUMBER = "8610501831"


def use_new_number(apps, schema_editor):
    SystemSettings = apps.get_model("customer_services", "SystemSettings")
    SystemSettings.objects.filter(contact_phone=OLD_NUMBER).update(contact_phone=NEW_NUMBER)


def use_old_number(apps, schema_editor):
    SystemSettings = apps.get_model("customer_services", "SystemSettings")
    SystemSettings.objects.filter(contact_phone=NEW_NUMBER).update(contact_phone=OLD_NUMBER)


class Migration(migrations.Migration):
    dependencies = [
        ("customer_services", "0014_deliveryassignment_latitude_and_more"),
    ]

    operations = [
        migrations.AlterField(
            model_name="systemsettings",
            name="contact_phone",
            field=models.CharField(default=NEW_NUMBER, max_length=20),
        ),
        migrations.RunPython(use_new_number, use_old_number),
    ]
