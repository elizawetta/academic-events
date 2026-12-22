from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("main", "0010_event_cancellation")]

    operations = [
        migrations.RenameModel(old_name="WroteTime", new_name="EventSlot"),
        migrations.RenameField(model_name="eventslot", old_name="time", new_name="start_time"),
        migrations.RenameField(model_name="studentevent", old_name="time", new_name="slot"),
        migrations.AlterModelOptions(
            name="eventslot", options={"ordering": ["event__start_time", "start_time"]},
        ),
        migrations.AlterField(
            model_name="eventslot",
            name="event",
            field=models.ForeignKey(
                to="main.event", on_delete=models.CASCADE, related_name="slots",
            ),
        ),
    ]
