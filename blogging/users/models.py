import uuid
from typing import ClassVar

from django.conf import settings
from django.contrib.auth.models import AbstractUser
from django.db import models
from django.db.models.signals import post_save
from django.dispatch import receiver
from django.urls import reverse

from .fields import EncryptedJSONField


class MembershipPlan(models.Model):
    class Tier(models.TextChoices):
        FREE = "free", "free"
        LITE = "lite", "lite"
        PREMIUM = "premium", "premium"

    tier = models.CharField(
        max_length=16, choices=Tier.choices, unique=True, primary_key=True
    )
    max_slots = models.PositiveSmallIntegerField()

    def __str__(self):
        return self.tier


class User(AbstractUser):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)


class PenName(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    nickname = models.CharField(max_length=255, unique=True)

    class Status(models.TextChoices):
        ACTIVE = "active", "active"
        ARCHIVED = "archived", "archived"
        SUSPENDED = "suspended", "suspended"
        PENDING_DELETION = "pending_deletion", "pending_deletion"

    class FollowPrivacy(models.TextChoices):
        PUBLIC = "public", "Public"
        PRIVATE = "private", "Private"

    class MessagePrivacy(models.TextChoices):
        ANYONE = "anyone", "Anyone"
        FOLLOWING_ONLY = "following_only", "Following only"
        FOLLOWERS_ONLY = "followers_only", "Followers only"
        MUTUAL = "mutual", "Mutual"
        NONE = "none", "None"

    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.ACTIVE, db_index=True
    )
    deletion_scheduled_at = models.DateTimeField(null=True, blank=True, db_index=True)
    bio = models.TextField(blank=True, max_length=500)
    follow_privacy = models.CharField(
        max_length=16,
        choices=FollowPrivacy.choices,
        default=FollowPrivacy.PRIVATE,
        db_index=True,
        help_text="Switching from private to public auto-accepts all pending follow requests.",
    )
    message_privacy = models.CharField(
        max_length=16,
        choices=MessagePrivacy.choices,
        default=MessagePrivacy.MUTUAL,
        db_index=True,
    )

    # TODO: Consider making DB changes for pending deletion, hardening this layer.
    @property
    def display_nickname(self):
        if self.status in (self.Status.PENDING_DELETION, self.Status.SUSPENDED):
            return "(N/A)"
        return self.nickname

    def get_absolute_url(self):
        return reverse("pen_profile", kwargs={"pen_name_slug": self.nickname})

    def __str__(self):
        return self.display_nickname


class UserProfile(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name="profile"
    )
    pen_name_ids = EncryptedJSONField(default=list, db_column="pen_names_encrypted")
    selected_pen_name_id = EncryptedJSONField(
        default=None, null=True, db_column="selected_pen_name_encrypted"
    )
    plan = models.ForeignKey(MembershipPlan, on_delete=models.PROTECT, default="free")

    def __str__(self):
        return f"profile:{self.user_id}"


class SecurityLog(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    timestamp = models.DateTimeField(auto_now_add=True, db_index=True)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="security_actions",
    )
    target_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name="security_targeted",
    )
    pen_name = models.ForeignKey(
        PenName, on_delete=models.SET_NULL, null=True, blank=True
    )
    action = models.CharField(max_length=64)
    reason = models.TextField(blank=True)
    target_url = models.CharField(
        max_length=512,
        blank=True,
        help_text="Link to target of the work (post/admin/report).",
    )

    class Meta:
        ordering: ClassVar[list] = ["-timestamp"]

    def __str__(self):
        return f"{self.timestamp} {self.actor} -> {self.target_user} {self.action}"


@receiver(post_save, sender=User)
def create_user_profile(sender, instance, created, **kwargs):
    if created:
        UserProfile.objects.get_or_create(user=instance)
