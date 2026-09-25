from django.core.management.base import BaseCommand

from moderation.models import ModerationSettings


class Command(BaseCommand):
    help = "Create singleton ModerationSettings id=1 with onboarding defaults (instance-specific)."

    def add_arguments(self, parser):
        parser.add_argument("--threshold", type=float, default=0.30)
        parser.add_argument("--min-interactions", type=int, default=10)
        parser.add_argument("--dwell-fraction", type=float, default=0.33)
        parser.add_argument("--base-censor", type=float, default=0.60)
        parser.add_argument("--alpha", type=int, default=1)
        parser.add_argument("--beta", type=int, default=9)
        parser.add_argument("--throttle", type=int, default=10)

    def handle(self, *args, **options):
        obj, created = ModerationSettings.objects.get_or_create(
            pk=1,
            defaults={
                "threshold": options["threshold"],
                "min_interactions": options["min_interactions"],
                "dwell_fraction": options["dwell_fraction"],
                "base_censor_threshold": options["base_censor"],
                "alpha": options["alpha"],
                "beta": options["beta"],
                "throttle_report_per_day": options["throttle"],
            },
        )
        if not created:
            # update if flags passed
            changed = False
            for k, v in [
                ("threshold", options["threshold"]),
                ("min_interactions", options["min_interactions"]),
                ("dwell_fraction", options["dwell_fraction"]),
                ("base_censor_threshold", options["base_censor"]),
                ("alpha", options["alpha"]),
                ("beta", options["beta"]),
                ("throttle_report_per_day", options["throttle"]),
            ]:
                if getattr(obj, k) != v:
                    setattr(obj, k, v)
                    changed = True
            if changed:
                obj.save()
                self.stdout.write(
                    self.style.SUCCESS(f"Updated ModerationSettings {obj}")
                )
            else:
                self.stdout.write(f"ModerationSettings already exists: {obj}")
        else:
            self.stdout.write(self.style.SUCCESS(f"Created ModerationSettings {obj}"))
