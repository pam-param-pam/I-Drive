from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("website", "0004_e2ee_fields")]

    operations = [
        migrations.RemoveField(model_name="file", name="e2ee_format_version"),
        migrations.RemoveField(model_name="file", name="e2ee_kdf_memory_kib"),
        migrations.RemoveField(model_name="file", name="e2ee_kdf_passes"),
        migrations.RemoveField(model_name="file", name="e2ee_kdf_parallelism"),
        migrations.RemoveField(model_name="historicalfile", name="e2ee_format_version"),
        migrations.RemoveField(model_name="historicalfile", name="e2ee_kdf_memory_kib"),
        migrations.RemoveField(model_name="historicalfile", name="e2ee_kdf_passes"),
        migrations.RemoveField(model_name="historicalfile", name="e2ee_kdf_parallelism"),
    ]
