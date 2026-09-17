from django.core.management.base import BaseCommand
from django.utils import timezone

from users.models import PenName, UserProfile


# TODO: Add better logging. Especially here.
class Command(BaseCommand):
    help = "Anonymize pending_deletion pen names after 30d and strip them from vaults (frees slot)"

    def handle(self, *args, **options):
        now = timezone.now()
        to_purge = list(
            PenName.objects.filter(
                status=PenName.Status.PENDING_DELETION,
                deletion_scheduled_at__lt=now,
            )
        )
        if not to_purge:
            self.stdout.write("no pen names to purge")
            return
        purged_ids = {str(pen_name.pk) for pen_name in to_purge}
        for pen_name in to_purge:
            # TODO: Consider changing this to something random?
            pen_name.nickname = f"deleted-{pen_name.pk}"
        PenName.objects.bulk_update(to_purge, ["nickname"])

        stripped = 0
        for profile in UserProfile.objects.iterator():
            ids = profile.pen_name_ids
            new_ids = [pen_id for pen_id in ids if pen_id not in purged_ids]
            if len(new_ids) != len(ids):
                profile.pen_name_ids = new_ids
                if profile.selected_pen_name_id in purged_ids:
                    profile.selected_pen_name_id = new_ids[0] if new_ids else None
                profile.save(update_fields=["pen_name_ids", "selected_pen_name_id"])
                stripped += 1

        self.stdout.write(
            f"anonymized {len(purged_ids)} pen names, stripped {stripped} vaults"
        )
