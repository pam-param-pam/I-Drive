from django.conf import settings
from django.core.cache import caches
from django.core.management.base import BaseCommand, CommandError


class Command(BaseCommand):
    help = "Clear all entries from every configured Redis cache."

    def handle(self, *args, **options):
        redis_cache_aliases = [
            alias
            for alias, config in settings.CACHES.items()
            if "redis" in config.get("BACKEND", "").lower()
        ]

        if not redis_cache_aliases:
            raise CommandError("No Redis cache is configured.")

        for alias in redis_cache_aliases:
            caches[alias].clear()
            self.stdout.write(
                self.style.SUCCESS(f"Cleared Redis cache {alias!r}.")
            )
