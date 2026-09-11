import uuid
from typing import ClassVar

from django.db import models
from django.utils import timezone


class Follow(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    follower = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="following",
    )
    following = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="followers",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=["follower", "following"], name="unique_follow"),
            models.CheckConstraint(
                condition=~models.Q(follower=models.F("following")),
                name="follower_not_self",
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["following", "-created_at"]),
            models.Index(fields=["follower", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.follower_id} -> {self.following_id}"


class FollowRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        DISALLOWED = "disallowed", "Disallowed"

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    requester = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="outgoing_follow_requests",
    )
    target = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="incoming_follow_requests",
    )
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    expires_at = models.DateTimeField(db_index=True)
    declined_at = models.DateTimeField(null=True, blank=True)
    attempt_count = models.PositiveSmallIntegerField(default=1)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=["requester", "target"], name="unique_follow_request"),
            models.CheckConstraint(
                condition=~models.Q(requester=models.F("target")),
                name="requester_not_target",
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["target", "status"]),
            models.Index(fields=["requester", "status"]),
        ]

    def is_expired(self):
        return self.status == self.Status.PENDING and timezone.now() > self.expires_at

    def __str__(self):
        return f"{self.requester_id} -> {self.target_id} {self.status}"
