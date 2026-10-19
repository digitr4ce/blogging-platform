import difflib
import logging
import re

import nh3
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count

from blogging_services.models import Post
from moderation.detectors import censor_score
from moderation.models import (
    ModerationSettings,
    PenNameReputation,
    PostView,
    Report,
    ReportNotification,
)
from social.models import (
    Comment,
    Conversation,
    ConversationParticipant,
    Follow,
    Message,
)
from users.models import PenName

logger = logging.getLogger(__name__)

REPORT_TARGET_REGISTRY = {
    Report.TargetType.POST: {
        "model_class": Post,
        "select_related_field": ["pen_name"],
        "block_pen_attribute": "pen_name",
        "snapshot_attr": None,
        "missing_prefix": "post",
    },
    Report.TargetType.CONVERSATION: {
        "model_class": Conversation,
        "select_related_field": None,
        "block_pen_attribute": None,
        "snapshot_attr": "subject",
        "missing_prefix": "conversation",
    },
    Report.TargetType.PEN_NAME: {
        "model_class": PenName,
        "select_related_field": None,
        "block_pen_attribute": "self",
        "snapshot_attr": "bio",
        "missing_prefix": "pen",
    },
    Report.TargetType.COMMENT: {
        "model_class": Comment,
        "select_related_field": ["author", "post"],
        "block_pen_attribute": "author",
        "snapshot_attr": "body",
        "missing_prefix": "comment",
    },
}


def estimate_reading_time(content: str) -> int:
    words = len(re.findall(r"\w+", nh3.clean(content or "")))
    return max(30, int(words / 200 * 60))


def _shingles(text: str, shingle_size=3) -> set[str]:
    """Overlapping word n-grams ("the cat sat" -> "the cat", "cat sat") for near-duplicate detection."""
    tokens = re.findall(r"[a-z0-9]{2,}", nh3.clean(text or "").lower())
    if not tokens:
        return set()
    if len(tokens) < shingle_size:
        return {" ".join(tokens)}
    return {
        " ".join(tokens[start_index : start_index + shingle_size])
        for start_index in range(len(tokens) - shingle_size + 1)
    }


def is_high_quality_comment(comment_text: str, post_content: str) -> tuple[bool, str]:
    if comment_text is None:
        return False, "empty"
    stripped_comment = comment_text.strip()
    if len(stripped_comment) < 40:
        return False, f"length {len(stripped_comment)} <40"
    # TODO: suggest "this is long, turn it into an essay?" when len(stripped_comment) > 2000.
    # Only the first 2000 chars feed the checks below to bound their cost.
    checked_comment = stripped_comment[:2000]
    words = re.findall(r"\w+", checked_comment)
    if len(words) < 8:
        return False, f"only {len(words)} words <8"
    unique_word_count = len({word.lower() for word in words})
    if unique_word_count / max(1, len(words)) < 0.4:
        return False, "low lexical diversity"
    if re.search(r"(.)\1{4,}", checked_comment):
        return False, "repeated chars"
    normalized_comment = nh3.clean(checked_comment).lower()
    normalized_post = nh3.clean(post_content or "").lower()
    if len(normalized_comment) > 30 and normalized_comment in normalized_post:
        return False, "verbatim copy of post"
    similarity_ratio = difflib.SequenceMatcher(
        None, normalized_comment, normalized_post
    ).ratio()
    if similarity_ratio > 0.80:
        return False, f"too similar to post ({similarity_ratio:.2f})"
    comment_shingles = _shingles(normalized_comment)
    post_shingles = _shingles(normalized_post)
    shared_count = len(comment_shingles & post_shingles)
    total_count = len(comment_shingles | post_shingles)
    jaccard_score = 0.0
    if total_count:
        jaccard_score = shared_count / total_count
    if jaccard_score > 0.80:
        return False, f"shingle overlap {jaccard_score:.2f} >0.80"
    if (
        comment_shingles
        and (len(comment_shingles - post_shingles) / len(comment_shingles)) < 0.30
    ):
        return False, "not novel (paraphrased copy)"
    # TODO: add semantic similarity (embeddings + cosine threshold) for on-topic detection
    return True, "ok"


# TODO: Is this right? Investigate.
def bayesian_ratio(post) -> float:
    moderation_settings = ModerationSettings.get_solo()
    reading = estimate_reading_time(getattr(post, "content", "") or "")
    dwell_needed = reading * moderation_settings.dwell_fraction
    interacting_ids = set()
    for post_view_row in PostView.objects.filter(post=post, is_noscript=False).values(
        "pen_name_id", "dwell_seconds"
    ):
        if post_view_row["dwell_seconds"] >= dwell_needed:
            interacting_ids.add(post_view_row["pen_name_id"])
    follower_ids = set(
        Follow.objects.filter(following=post.pen_name).values_list(
            "follower_id", flat=True
        )
    )
    interacting_ids |= follower_ids

    interacting_count = len(interacting_ids)
    if interacting_count < moderation_settings.min_interactions:
        return 0.0
    reporters = (
        Report.objects.filter(
            target_type=Report.TargetType.POST,
            target_id=str(post.id),
            status=Report.Status.PENDING,
        )
        .values("reporter")
        .distinct()
        .count()
    )
    return (reporters + moderation_settings.alpha) / (
        interacting_count + moderation_settings.alpha + moderation_settings.beta
    )


def should_auto_queue(text: str, pen_name) -> bool:
    moderation_settings = ModerationSettings.get_solo()
    reputation_entry, _ = PenNameReputation.objects.get_or_create(pen_name=pen_name)
    score = censor_score(text) * (1.2 - reputation_entry.score * 0.5)
    return score > moderation_settings.base_censor_threshold


def update_reputation_on_moderation(pen_name, approved: bool):
    reputation_entry, _ = PenNameReputation.objects.get_or_create(pen_name=pen_name)
    if approved:
        reputation_entry.score = min(1.0, reputation_entry.score + 0.02)
    else:
        reputation_entry.score = max(0.0, reputation_entry.score - 0.15)
    reputation_entry.save(update_fields=["score"])
    return reputation_entry


@transaction.atomic
def screen_comment(comment):
    if not should_auto_queue(comment.body, comment.author):
        return False
    comment.is_hidden = True
    comment.save(update_fields=["is_hidden"])
    Report.objects.get_or_create(
        reporter=comment.author,
        target_type=Report.TargetType.COMMENT,
        target_id=str(comment.id),
        status=Report.Status.PENDING,
        auto_flagged=True,
        defaults={
            "target_url": comment.get_absolute_url(),
            "target_snapshot": comment.body[: Report.SNAPSHOT_MAX_LENGTH],
            "reason": "auto_flagged: word-list triggered",
        },
    )
    return True


def is_post_above_hide_threshold(target_id, hide_score_threshold):
    reported_post = fetch_report_target(Report.TargetType.POST, target_id)
    if reported_post is None:
        return None
    return bayesian_ratio(reported_post) > hide_score_threshold


def apply_report_visibility_action(report, visibility_action):
    if report.target_type == Report.TargetType.COMMENT:
        reported_comment = fetch_report_target(report.target_type, report.target_id)
        if reported_comment is None:
            return
        reported_comment.is_hidden = visibility_action == "hide"
        reported_comment.save(update_fields=["is_hidden"])
        update_reputation_on_moderation(
            reported_comment.author,
            approved=visibility_action == "approve",
        )
        return
    if report.target_type != Report.TargetType.POST:
        return
    reported_post = fetch_report_target(report.target_type, report.target_id)
    if reported_post is None:
        return
    if visibility_action == "approve":
        reported_post.visibility = Post.Visibility.PUBLIC
        reported_post.save(update_fields=["visibility"])
        update_reputation_on_moderation(reported_post.pen_name, approved=True)
        return
    reported_post.visibility = Post.Visibility.PENDING_REVIEW
    reported_post.save(update_fields=["visibility"])
    update_reputation_on_moderation(reported_post.pen_name, approved=False)


def send_reporter_notification(report, decision_label, solved_by_user):
    try:
        ReportNotification.objects.create(
            pen_name=report.reporter,
            report=report,
            result=report.status,
            notes=report.moderator_notes[:500],
            solved_by=solved_by_user,
        )
    except Exception:
        logger.exception(
            "Failed to create ReportNotification for report %s",
            report.pk,
        )
    try:
        notify_reporter_via_inbox(
            report, decision_label, report.moderator_notes, solved_by_user
        )
    except Exception:
        logger.exception(
            "Failed to send inbox notification for report %s",
            report.pk,
        )


def fetch_report_target(target_type, target_id):
    target_config = REPORT_TARGET_REGISTRY.get(target_type)
    if target_config is None:
        return None
    model_class = target_config["model_class"]
    try:
        target_queryset = model_class.objects.all()
        select_related_field = target_config["select_related_field"]
        if select_related_field:
            target_queryset = target_queryset.select_related(*select_related_field)
        return target_queryset.get(id=target_id)
    except (model_class.DoesNotExist, ValueError, ValidationError):
        return None


def describe_report_target(report: Report) -> str:
    target_object = fetch_report_target(report.target_type, report.target_id)
    if target_object is None:
        missing_prefix = REPORT_TARGET_REGISTRY.get(report.target_type, {}).get(
            "missing_prefix", report.target_type
        )
        return f"{missing_prefix} #{str(report.target_id)[:8]}"
    if report.target_type == Report.TargetType.POST:
        return f'"{target_object.title}" by {target_object.pen_name.nickname}'
    if report.target_type == Report.TargetType.PEN_NAME:
        return f"pen {target_object.nickname}"
    if report.target_type == Report.TargetType.COMMENT:
        return (
            f"comment by {target_object.author.nickname}"
            f' on "{target_object.post.title}"'
        )
    return f"{report.target_type} #{str(report.target_id)[:8]}"


def notify_reporter_via_inbox(
    report: Report, decision_label: str, notes: str, solved_by
) -> None:
    reporter = report.reporter
    mod_pen, _ = PenName.objects.get_or_create(
        nickname="Moderation Team",
        defaults={"bio": "Automated moderation notifications. Do not reply."},
    )
    target_desc = describe_report_target(report)

    status_label = dict(Report.Status.choices).get(report.status, report.status)
    subject = f"Your report on {target_desc} has been {status_label.lower()} - {decision_label}"
    body_parts = [
        "Hello,",
        "",
        f"Your report on {target_desc} has been reviewed.",
        f"Outcome: {decision_label}",
    ]
    if notes:
        body_parts += ["", "Reasoning from the moderation team:", notes]
    body_parts += [
        "",
        f"Report ID: {report.id}",
        "View your reports: /moderation/my-reports/",
    ]
    body = "\n".join(body_parts)

    existing_conversation = (
        Conversation.objects.filter(participants__pen_name=mod_pen)
        .filter(participants__pen_name=reporter)
        .annotate(participant_count=Count("participants", distinct=True))
        .filter(participant_count=2)
        .first()
    )
    if existing_conversation is None:
        existing_conversation = Conversation.objects.create(subject=subject[:255])
        ConversationParticipant.objects.create(
            conversation=existing_conversation, pen_name=mod_pen
        )
        ConversationParticipant.objects.create(
            conversation=existing_conversation, pen_name=reporter
        )
    else:
        existing_conversation.subject = subject[:255]
        existing_conversation.save(update_fields=["subject", "updated_at"])
    Message.objects.create(
        conversation=existing_conversation, sender=mod_pen, body=body
    )
