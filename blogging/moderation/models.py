import uuid

from django.conf import settings
from django.db import models


class ModerationSettings(models.Model):
    id = models.PositiveSmallIntegerField(primary_key=True, default=1, editable=False)
    threshold = models.FloatField(
        default=0.30,
        help_text="Hide when Bayesian score exceeds this (e.g. 0.30 = 30% of eligible readers reporting). Instance-specific, superuser only.",
    )
    min_interactions = models.PositiveIntegerField(
        default=10,
        help_text="Minimum distinct eligible readers (dwell ≥ fraction) before hiding is evaluated. Prevents tiny-sample hides.",
    )
    dwell_fraction = models.FloatField(
        default=0.33,
        help_text="Fraction of estimated reading time a pen must spend (visible + intersecting) to count as 'eligible reader' for denominator.",
    )
    base_censor_threshold = models.FloatField(
        default=0.60,
        help_text="Word-list score (0-1) above which a new post is auto-queued for review. Lower = more sensitive.",
    )
    alpha = models.PositiveIntegerField(
        default=1,
        help_text="Bayesian prior 'fake' reporters — smoothing. Higher = harder to hide with few reports (default 1).",
    )
    beta = models.PositiveIntegerField(
        default=9,
        help_text="Bayesian prior 'fake' readers — smoothing. Higher = lower prior hide chance (default 9 gives ~10% prior = α/(α+β)). Increase to make small posts harder to hide.",
    )
    throttle_report_per_day = models.PositiveIntegerField(
        default=10,
        help_text="Max reports a single pen can file per day (anti-brigading).",
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = "Moderation Settings"
        verbose_name_plural = "Moderation Settings"

    def save(self, *args, **kwargs):
        self.pk = 1
        super().save(*args, **kwargs)

    @classmethod
    def get_solo(cls):
        obj, _ = cls.objects.get_or_create(pk=1)
        return obj

    def __str__(self):
        return f"ModerationSettings(thr={self.threshold}, min={self.min_interactions})"


class PenNameReputation(models.Model):
    pen_name = models.OneToOneField(
        "users.PenName",
        on_delete=models.CASCADE,
        primary_key=True,
        related_name="reputation",
    )
    score = models.FloatField(
        default=0.5, db_index=True, help_text="Hidden 0-1, never shown to user."
    )
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f"Reputation({self.pen_name_id}={self.score:.2f})"


class PostView(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pen_name = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="post_views",
        db_index=True,
    )
    post = models.ForeignKey(
        "blogging_services.Post",
        on_delete=models.CASCADE,
        related_name="post_views",
        db_index=True,
    )
    dwell_seconds = models.PositiveIntegerField(
        default=0,
        help_text="Active visible+intersecting seconds, capped 2*reading_time.",
    )
    is_noscript = models.BooleanField(
        default=False, help_text="Fallback pixel, excluded from interacting count."
    )
    viewed_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=["pen_name", "post"], name="unique_pen_post_view"
            ),
        ]
        indexes = [
            models.Index(fields=["post", "pen_name"]),
        ]

    def __str__(self):
        return f"PostView({self.pen_name_id} -> {self.post_id} {self.dwell_seconds}s)"


class Report(models.Model):
    class TargetType(models.TextChoices):
        POST = "post", "Post"
        CONVERSATION = "conversation", "Conversation"
        PEN_NAME = "pen_name", "Pen Name"
        COMMENT = "comment", "Comment"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        REVIEWED = "reviewed", "Reviewed"
        SOLVED = "solved", "Solved"
        DISMISSED = "dismissed", "Dismissed"

    class ModerationDecision(models.TextChoices):
        NO_VIOLATION = (
            "no_violation",
            "No violation — content does not breach guidelines",
        )
        VIOLATES_GUIDELINES = "violates", "Violates community guidelines — action taken"
        INCONCLUSIVE = "inconclusive", "Inconclusive — insufficient context, no action"

    SNAPSHOT_MAX_LENGTH = 2000

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    reporter = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="reports_made",
        db_index=True,
    )
    target_type = models.CharField(
        max_length=16, choices=TargetType.choices, db_index=True
    )
    target_id = models.CharField(
        max_length=64,
        db_index=True,
        help_text="Post id (int as str) or UUID str for conversation/pen_name.",
    )
    target_url = models.CharField(max_length=512, blank=True)
    target_snapshot = models.TextField(
        blank=True, help_text="Plaintext copy at report time."
    )
    reason = models.TextField(help_text="Max 2000, sanitized via nh3.clean.")
    status = models.CharField(
        max_length=16, choices=Status.choices, default=Status.PENDING, db_index=True
    )
    auto_flagged = models.BooleanField(
        default=False, db_index=True, help_text="True if created by auto-moderation."
    )
    moderator_decision = models.CharField(
        max_length=16,
        choices=ModerationDecision.choices,
        blank=True,
        default="",
        help_text="Required when solving — pick outcome or leave blank to use notes only.",
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    solved_at = models.DateTimeField(null=True, blank=True)
    solved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name="reports_solved",
    )
    moderator_notes = models.TextField(
        blank=True,
        help_text="Free-text reasoning shown to reporter in inbox notification (if 'notify' action).",
    )

    class Meta:
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["reporter", "target_type", "target_id"],
                condition=models.Q(status="pending"),
                name="unique_pending_report_per_reporter_target",
            ),
        ]
        indexes = [
            models.Index(fields=["target_type", "target_id"]),
            models.Index(fields=["status", "auto_flagged"]),
        ]

    def __str__(self):
        return f"Report({self.target_type}:{str(self.target_id)[:8]} by {str(self.reporter_id)[:8]} {self.status})"


class ReportNotification(models.Model):
    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    pen_name = models.ForeignKey(
        "users.PenName",
        on_delete=models.CASCADE,
        related_name="report_notifications",
        db_index=True,
    )
    report = models.ForeignKey(
        Report, on_delete=models.CASCADE, related_name="notifications"
    )
    result = models.CharField(max_length=16, choices=Report.Status.choices)
    notes = models.TextField(blank=True)
    solved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True
    )
    is_read = models.BooleanField(default=False, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)

    class Meta:
        ordering = ["-created_at"]

    def __str__(self):
        return f"Notification({self.pen_name_id} {self.result})"


class HiddenQueue(Report):
    class Meta:
        proxy = True
        verbose_name = "Hidden / Pending Review"
        verbose_name_plural = "Hidden / Pending Review"


class VisibleQueue(Report):
    class Meta:
        proxy = True
        verbose_name = "Reported / Visible"
        verbose_name_plural = "Reported / Visible"
