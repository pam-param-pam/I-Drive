import secrets

from django.db import migrations, models

import website.models.namespace_models


def backfill_event_keys(apps, schema_editor):
    lock_scopes = apps.get_model("website", "FolderLockScope")
    scopes = lock_scopes.objects.using(schema_editor.connection.alias)
    for scope_id in scopes.values_list("pk", flat=True).iterator():
        scopes.filter(pk=scope_id).update(event_key=secrets.token_hex(32))


class Migration(migrations.Migration):
    dependencies = [("website", "0001_initial")]

    operations = [
        migrations.AddField(
            model_name="folderlockscope",
            name="event_key",
            field=models.CharField(max_length=64, null=True, editable=False),
        ),
        migrations.RunPython(backfill_event_keys, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="folderlockscope",
            name="event_key",
            field=models.CharField(max_length=64, default=website.models.namespace_models.generate_folder_event_key, editable=False),
        ),
    ]
