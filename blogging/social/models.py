import uuid
from enum import StrEnum
from typing import ClassVar

import nh3
from django.db import models
from django.db.models.signals import post_delete
from django.dispatch import receiver
from django.utils import timezone
from django.utils.text import slugify
from users.fields import EncryptedTextField


class ExcludeMode(StrEnum):
    BOTH = "both"
    BLOCKED = "blocked"
    MUTED = "muted"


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
            models.UniqueConstraint(
                fields=["follower", "following"], name="unique_follow"
            ),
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


class Block(models.Model):
    """
    Block = the user no longer sees my profile (404). I no longer see their profile.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    blocker = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="blocks_initiated",
    )
    blocked = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="blocks_received",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=["blocker", "blocked"], name="unique_block"),
            models.CheckConstraint(
                condition=~models.Q(blocker=models.F("blocked")),
                name="blocker_not_blocked",
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["blocker", "-created_at"]),
            models.Index(fields=["blocked", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.blocker_id} -> {self.blocked_id} [block]"


class Mute(models.Model):
    """
    Mute = I no longer see this user's posts.
    """

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    muter = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="mutes_initiated",
    )
    muted = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="mutes_received",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=["muter", "muted"], name="unique_mute"),
            models.CheckConstraint(
                condition=~models.Q(muter=models.F("muted")),
                name="muter_not_muted",
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["muter", "-created_at"]),
            models.Index(fields=["muted", "-created_at"]),
        ]

    def __str__(self):
        return f"{self.muter_id} -> {self.muted_id} [mute]"


def has_block_between(first_pen, second_pen):
    return Block.objects.filter(
        models.Q(blocker=first_pen, blocked=second_pen)
        | models.Q(blocker=second_pen, blocked=first_pen)
    ).exists()


def blocked_ids_for_pen_name(actor_pen_name):
    blocked_pen_ids = set(
        Block.objects.filter(blocker=actor_pen_name).values_list(
            "blocked_id", flat=True
        )
    )
    blocked_pen_ids |= set(
        Block.objects.filter(blocked=actor_pen_name).values_list(
            "blocker_id", flat=True
        )
    )
    return blocked_pen_ids


def muted_ids_for_pen_name(actor_pen_name):
    return set(
        Mute.objects.filter(muter=actor_pen_name).values_list("muted_id", flat=True)
    )


class FollowRequestQuerySet(models.QuerySet):
    def pending_for(self, pen_name):
        return self.filter(
            target=pen_name,
            status=self.model.Status.PENDING,
            expires_at__gt=timezone.now(),
        )


class FollowRequest(models.Model):
    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        ACCEPTED = "accepted", "Accepted"
        DECLINED = "declined", "Declined"
        # Do not allow any more follow requests from the pen name.
        # TODO: Add post visibility setting - followers-only.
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

    objects = FollowRequestQuerySet.as_manager()

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["requester", "target"], name="unique_follow_request"
            ),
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


class Tag(models.Model):
    name = models.SlugField(max_length=64, unique=True, db_index=True)

    def save(self, *args, **kwargs):
        if self.name:
            self.name = slugify(self.name).lower()[:64]
        super().save(*args, **kwargs)

    def __str__(self):
        return self.name


class PostTag(models.Model):
    post = models.ForeignKey(
        "blogging_services.Post",
        on_delete=models.CASCADE,
        related_name="post_tags",
    )
    tag = models.ForeignKey(
        Tag,
        on_delete=models.CASCADE,
        related_name="posttag",
    )

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(fields=["post", "tag"], name="unique_post_tag"),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["tag"]),
        ]

    def __str__(self):
        return f"{self.post_id} -> {self.tag_id}"


class TopicSubscription(models.Model):
    pen_name = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="topic_subscriptions",
    )
    tag = models.ForeignKey(Tag, on_delete=models.CASCADE, related_name="subscribers")
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["pen_name", "tag"], name="unique_topic_subscription"
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["pen_name"]),
            models.Index(fields=["tag"]),
        ]

    def __str__(self):
        return f"{self.pen_name_id} -> {self.tag_id}"


class Conversation(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    subject = models.CharField(max_length=255, blank=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True, db_index=True)

    class Meta:
        ordering: ClassVar[list] = ["-updated_at"]

    def __str__(self):
        return f"conv:{self.pk} {self.subject[:30]}"


class ConversationParticipant(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="participants"
    )
    pen_name = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="conversation_participants",
    )
    last_read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints: ClassVar[list] = [
            models.UniqueConstraint(
                fields=["conversation", "pen_name"], name="unique_participant"
            ),
        ]
        indexes: ClassVar[list] = [
            models.Index(fields=["pen_name"]),
            models.Index(fields=["conversation"]),
        ]

    def __str__(self):
        return f"{self.pen_name_id} @ {self.conversation_id}"


class Message(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    conversation = models.ForeignKey(
        Conversation, on_delete=models.CASCADE, related_name="messages"
    )
    sender = models.ForeignKey(
        "users.PenName", on_delete=models.CASCADE, related_name="sent_messages"
    )
    parent = models.ForeignKey(
        "self", on_delete=models.SET_NULL, null=True, blank=True, related_name="replies"
    )
    body = EncryptedTextField()
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering: ClassVar[list] = ["created_at"]
        indexes: ClassVar[list] = [
            models.Index(fields=["conversation", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if self.body:
            self.body = nh3.clean(self.body)
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.sender_id} -> {self.conversation_id} {self.created_at}"


class Comment(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    post = models.ForeignKey(
        "blogging_services.Post",
        on_delete=models.CASCADE,
        related_name="comments",
    )
    author = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="comments",
    )
    parent = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="replies",
    )
    thread_root = models.ForeignKey(
        "self",
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name="thread_descendants",
    )
    depth = models.PositiveSmallIntegerField(default=0)
    body = models.TextField(max_length=5000)
    owner_user_id = EncryptedTextField(null=True, blank=True, editable=False)
    is_deleted = models.BooleanField(default=False, db_index=True)
    is_hidden = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering: ClassVar[list[str]] = ["created_at"]
        constraints: ClassVar[list[models.BaseConstraint]] = [
            models.CheckConstraint(
                condition=~models.Q(parent=models.F("id")),
                name="comment_parent_not_self",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["post", "thread_root", "created_at"]),
            models.Index(fields=["post", "parent", "created_at"]),
            models.Index(fields=["post", "created_at"]),
        ]

    def save(self, *args, **kwargs):
        if self.body:
            self.body = nh3.clean(self.body)
        if self.parent_id:
            parent = self.parent
            if parent.post_id != self.post_id:
                raise ValueError("Comment parent must belong to the same post")
            self.thread_root = parent.thread_root or parent
            self.depth = parent.depth + 1
        else:
            self.thread_root = None
            self.depth = 0
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return f"{self.post.get_absolute_url()}#comment-{self.pk}"

    def __str__(self):
        return f"Comment({self.author.nickname} @ {self.post_id})"


def can_message(sender_pen, recipient_pen):
    if has_block_between(sender_pen, recipient_pen):
        return False
    privacy = recipient_pen.message_privacy
    is_following = Follow.objects.filter(
        follower=sender_pen, following=recipient_pen
    ).exists()
    is_followed_by = Follow.objects.filter(
        follower=recipient_pen, following=sender_pen
    ).exists()
    is_mutual = is_following and is_followed_by
    allowed_by_privacy = {
        recipient_pen.MessagePrivacy.ANYONE: True,
        recipient_pen.MessagePrivacy.NONE: False,
        recipient_pen.MessagePrivacy.FOLLOWING_ONLY: is_followed_by,
        recipient_pen.MessagePrivacy.FOLLOWERS_ONLY: is_following,
        recipient_pen.MessagePrivacy.MUTUAL: is_mutual,
    }
    return allowed_by_privacy.get(privacy, False)


@receiver(post_delete, sender=PostTag)
def _delete_orphan_tag_on_posttag_delete(sender, instance, **kwargs):
    Tag.objects.filter(pk=instance.tag_id, posttag__isnull=True).delete()


@receiver(post_delete, sender="blogging_services.Post")
def _delete_orphan_tags_on_post_delete(sender, instance, **kwargs):
    Tag.objects.filter(posttag__isnull=True).delete()
