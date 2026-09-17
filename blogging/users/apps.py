from django.apps import AppConfig
from django.db.models.signals import post_migrate


def _seed_membership_plans(sender, **kwargs):
    from .models import MembershipPlan

    MembershipPlan.objects.get_or_create(
        tier=MembershipPlan.Tier.FREE, defaults={"max_slots": 2}
    )
    MembershipPlan.objects.get_or_create(
        tier=MembershipPlan.Tier.LITE, defaults={"max_slots": 5}
    )
    MembershipPlan.objects.get_or_create(
        tier=MembershipPlan.Tier.PREMIUM, defaults={"max_slots": 10}
    )


class UsersConfig(AppConfig):
    name = "users"

    def ready(self):
        post_migrate.connect(_seed_membership_plans, sender=self)
