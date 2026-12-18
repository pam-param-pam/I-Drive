from django.db import migrations, models


class Migration(migrations.Migration):
    dependencies = [("website", "0003_alter_file_id_alter_folder_id_alter_fragment_id_and_more")]

    operations = [
        migrations.AddField(model_name="usersettings", name="end_to_end_encryption", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="file", name="end_to_end_encryption", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="file", name="e2ee_salt", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_counter", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_verifier", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_kdf_memory_kib", field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_kdf_passes", field=models.PositiveSmallIntegerField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_kdf_parallelism", field=models.PositiveSmallIntegerField(null=True)),
        migrations.AddField(model_name="file", name="e2ee_format_version", field=models.PositiveSmallIntegerField(null=True)),
        migrations.AddField(model_name="historicalfile", name="end_to_end_encryption", field=models.BooleanField(default=False)),
        migrations.AddField(model_name="historicalfile", name="e2ee_salt", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_counter", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_verifier", field=models.BinaryField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_kdf_memory_kib", field=models.PositiveIntegerField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_kdf_passes", field=models.PositiveSmallIntegerField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_kdf_parallelism", field=models.PositiveSmallIntegerField(null=True)),
        migrations.AddField(model_name="historicalfile", name="e2ee_format_version", field=models.PositiveSmallIntegerField(null=True)),
    ]
