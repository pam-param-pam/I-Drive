from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection


class Command(BaseCommand):
    help = (
        "Delete the complete application schema from the development PostgreSQL "
        "database and recreate an empty public schema."
    )

    def handle(self, *args, **options):
        if not settings.IS_DEV_ENV:
            raise CommandError("Refusing to clean PostgreSQL because IS_DEV_ENV is not true.")

        if connection.vendor != "postgresql":
            raise CommandError(
                "clear_postgress_data_and_schema only supports PostgreSQL; "
                f"the active database vendor is {connection.vendor!r}."
            )

        database_name = connection.settings_dict["NAME"]
        confirmation = input(
            f"This will permanently delete all data and schema objects from "
            f"PostgreSQL database {database_name!r}. Type 'yes' to continue: "
        )
        if confirmation.strip().lower() != "yes":
            self.stdout.write(self.style.WARNING("Database cleanup cancelled."))
            return

        self.stdout.write(
            self.style.WARNING(f"Cleaning all application data and schema objects from {database_name!r}...")
        )

        with connection.cursor() as cursor:
            cursor.execute("DROP SCHEMA IF EXISTS public CASCADE")
            cursor.execute("CREATE SCHEMA public AUTHORIZATION CURRENT_USER")
            cursor.execute("GRANT ALL ON SCHEMA public TO CURRENT_USER")
            cursor.execute("GRANT USAGE ON SCHEMA public TO PUBLIC")

        self.stdout.write(
            self.style.SUCCESS(
                "PostgreSQL public schema recreated. Run `python manage.py migrate` "
                "before starting the application."
            )
        )
