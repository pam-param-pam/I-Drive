from django.contrib.auth.models import User
from django.core.management.base import BaseCommand, CommandError

from website.tasks.cleanup.discord import cleanup_dangling_discord_files


class Command(BaseCommand):
    help = (
        "Delete dangling Discord messages across the user's complete channel "
        "history. Messages newer than six hours remain protected."
    )

    def add_arguments(self, parser):
        parser.add_argument("--user-id", required=True, type=int)

    def handle(self, *args, **options):
        user_id = options["user_id"]
        if not User.objects.filter(pk=user_id).exists():
            raise CommandError(f"User {user_id} does not exist")

        self.stdout.write(f"Cleaning dangling Discord messages for user {user_id} without an age cutoff...")
        result = cleanup_dangling_discord_files(user_id, days=None)

        for error in result["errors"]:
            self.stderr.write(self.style.ERROR(error))

        self.stdout.write(self.style.SUCCESS(f"Deleted {result['deleted']} dangling Discord messages."))

        if result["errors"]:
            raise CommandError(f"Cleanup completed with {len(result['errors'])} channel error(s).")
