import difflib
import re

import nh3

from blogging_services.models import Post
from moderation.detectors import censor_score
from moderation.models import ModerationSettings, PenNameReputation, PostView, Report
from social.models import Conversation, ConversationParticipant, Follow, Message
from users.models import PenName

# Maps each reportable target type to its model and block-check rule.
# To support COMMENT later, add one entry here. `block_pen_attribute` is
# the attribute on the target holding the pen to check blocks against,
# `"self"` when the target itself is the pen, None when n/a.
# `snapshot_attr` is the single-text field used for the report snapshot,
# None when the target needs a custom snapshot builder (POST).
REPORT_TARGET_REGISTRY = {
    Report.TargetType.POST: {
        "model_class": Post,
        "select_related_field": "pen_name",
        "block_pen_attribute": "pen_name",
        "snapshot_attr": None,
    },
    Report.TargetType.CONVERSATION: {
        "model_class": Conversation,
        "select_related_field": None,
        "block_pen_attribute": None,
        "snapshot_attr": "subject",
    },
    Report.TargetType.PEN_NAME: {
        "model_class": PenName,
        "select_related_field": None,
        "block_pen_attribute": "self",
        "snapshot_attr": "bio",
    },
}

_STOPWORDS = {
    "the",
    "a",
    "an",
    "and",
    "or",
    "but",
    "in",
    "on",
    "at",
    "to",
    "for",
    "of",
    "with",
    "by",
    "is",
    "are",
    "was",
    "were",
    "be",
    "been",
    "have",
    "has",
    "had",
    "do",
    "does",
    "did",
    "will",
    "would",
    "could",
    "should",
    "it",
    "this",
    "that",
    "these",
    "those",
    "i",
    "you",
    "he",
    "she",
    "we",
    "they",
    "me",
    "him",
    "her",
    "us",
    "them",
    "my",
    "your",
    "his",
    "its",
    "our",
    "their",
}


def _tokenize(text: str) -> list[str]:
    text = nh3.clean(text or "").lower()
    return re.findall(r"[a-z0-9]{2,}", text)


def _word_set(text: str) -> set[str]:
    return {word for word in _tokenize(text) if word not in _STOPWORDS}


def estimate_reading_time(content: str) -> int:
    words = len(re.findall(r"\w+", nh3.clean(content or "")))
    # 200 wpm, floor 30s
    return max(30, int(words / 200 * 60))


def _shingles(text: str, shingle_size=3) -> set[str]:
    tokens = _tokenize(text)
    if len(tokens) < shingle_size:
        return {" ".join(tokens)} if tokens else set()
    return {
        " ".join(tokens[index : index + shingle_size])
        for index in range(len(tokens) - shingle_size + 1)
    }


def is_high_quality_comment(comment_text: str, post_content: str) -> tuple[bool, str]:
    """Return (is_high_quality, reason). Deterministic, no ML."""
    if comment_text is None:
        return False, "empty"
    stripped_comment = comment_text.strip()
    if not (40 <= len(stripped_comment) <= 2000):
        return False, f"length {len(stripped_comment)} not in [40,2000]"
    words = re.findall(r"\w+", stripped_comment)
    if len(words) < 8:
        return False, f"only {len(words)} words <8"
    unique_word_count = len({word.lower() for word in words})
    if unique_word_count / max(1, len(words)) < 0.4:
        return False, "low lexical diversity"
    # repeated char / low entropy
    if re.search(r"(.)\1{4,}", stripped_comment):
        return False, "repeated chars"
    # normalize for copy checks
    normalized_comment = nh3.clean(stripped_comment).lower()
    normalized_post = nh3.clean(post_content or "").lower()
    if len(normalized_comment) > 30 and normalized_comment in normalized_post:
        return False, "verbatim copy of post"
    # difflib ratio
    if normalized_comment and normalized_post:
        similarity_ratio = difflib.SequenceMatcher(
            None, normalized_comment, normalized_post
        ).ratio()
        if similarity_ratio > 0.80:
            return False, f"too similar to post ({similarity_ratio:.2f})"
        comment_shingles = _shingles(normalized_comment, 3)
        post_shingles = _shingles(normalized_post, 3)
        if comment_shingles and post_shingles:
            shared_count = len(comment_shingles & post_shingles)
            total_count = len(comment_shingles | post_shingles)
            jaccard_score = shared_count / total_count if total_count else 0
            if jaccard_score > 0.80:
                return False, f"shingle overlap {jaccard_score:.2f} >0.80"
            # novelty: at least 30% novel 3-grams
            if (
                len(comment_shingles) > 0
                and (len(comment_shingles - post_shingles) / len(comment_shingles))
                < 0.30
            ):
                return False, "not novel (paraphrased copy)"
    # on-topic
    comment_words = _word_set(normalized_comment)
    post_words = _word_set(normalized_post)
    if post_words:
        word_overlap = (
            len(comment_words & post_words) / len(comment_words | post_words)
            if (comment_words | post_words)
            else 0
        )
        # fallback for short posts: length already validated, consider on-topic
        post_word_count = len(re.findall(r"\w+", normalized_post))
        if post_word_count >= 50 and word_overlap < 0.15:
            # check tag/rare token: at least one shared word longer than 5 chars
            has_long_shared_word = any(
                len(shared_word) > 5 for shared_word in (comment_words & post_words)
            )
            if not has_long_shared_word:
                return False, f"off-topic jaccard {word_overlap:.2f} <0.15"
    return True, "ok"


def get_reputation(pen_name) -> PenNameReputation:
    reputation_entry, _ = PenNameReputation.objects.get_or_create(pen_name=pen_name)
    return reputation_entry


def bayesian_ratio(post) -> float:
    moderation_settings = ModerationSettings.get_solo()
    # interacting: dwell qualified + high-quality comment authors (TODO comment model) + followers
    # For now, only PostView dwell + Follow; comment part returns 0 until Comment exists
    reading = estimate_reading_time(getattr(post, "content", "") or "")
    dwell_needed = reading * moderation_settings.dwell_fraction
    interacting_ids = set()
    # PostView dwell qualified, exclude noscript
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

    # windowed: only last 30d of PostView considered for interacting
    # we already have full set; if you want windowing, filter viewed_at__gte=now-30d above

    windowed = len(interacting_ids)
    if windowed < moderation_settings.min_interactions:
        return 0.0
    # reporters distinct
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
    if reporters == 0:
        # still compute with prior to show low ratio
        return (0 + moderation_settings.alpha) / (
            windowed + moderation_settings.alpha + moderation_settings.beta
        )
    return (reporters + moderation_settings.alpha) / (
        windowed + moderation_settings.alpha + moderation_settings.beta
    )


def should_auto_queue(text: str, pen_name) -> bool:
    moderation_settings = ModerationSettings.get_solo()
    reputation_score = get_reputation(pen_name).score
    score = censor_score(text) * (1.2 - reputation_score * 0.5)
    return score > moderation_settings.base_censor_threshold


def update_reputation_on_moderation(pen_name, approved: bool):
    reputation_entry = get_reputation(pen_name)
    if approved:
        reputation_entry.score = min(1.0, reputation_entry.score + 0.02)
    else:
        reputation_entry.score = max(0.0, reputation_entry.score - 0.15)
    reputation_entry.save(update_fields=["score"])
    return reputation_entry


def get_moderation_pen() -> PenName:
    pen, _ = PenName.objects.get_or_create(
        nickname="Moderation Team",
        defaults={"bio": "Automated moderation notifications. Do not reply."},
    )
    return pen


def notify_reporter_via_inbox(
    report: Report, decision_label: str, notes: str, solved_by
) -> None:
    reporter = report.reporter
    mod_pen = get_moderation_pen()
    # Build subject/body for inbox
    if report.target_type == Report.TargetType.POST:
        try:
            post = Post.objects.get(id=report.target_id)
            target_desc = f'"{post.title}" by {post.pen_name.nickname}'
        except Post.DoesNotExist:
            target_desc = f"post #{str(report.target_id)[:8]}"
    elif report.target_type == Report.TargetType.PEN_NAME:
        try:
            pen = PenName.objects.get(id=report.target_id)
            target_desc = f"pen {pen.nickname}"
        except PenName.DoesNotExist:
            target_desc = f"pen #{str(report.target_id)[:8]}"
    else:
        target_desc = f"{report.target_type} #{str(report.target_id)[:8]}"

    status_label = dict(Report.Status.choices).get(report.status, report.status)
    subject = f"Your report on {target_desc} has been {status_label.lower()} — {decision_label}"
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

    conv = None
    for cand in Conversation.objects.filter(participants__pen_name=mod_pen).filter(
        participants__pen_name=reporter
    ):
        if ConversationParticipant.objects.filter(conversation=cand).count() == 2:
            pids = set(
                ConversationParticipant.objects.filter(conversation=cand).values_list(
                    "pen_name_id", flat=True
                )
            )
            if pids == {mod_pen.pk, reporter.pk}:
                conv = cand
                break
    if not conv:
        conv = Conversation.objects.create(subject=subject[:255])
        ConversationParticipant.objects.create(conversation=conv, pen_name=mod_pen)
        ConversationParticipant.objects.create(conversation=conv, pen_name=reporter)
    else:
        conv.subject = subject[:255]
        conv.save(update_fields=["subject", "updated_at"])
    Message.objects.create(conversation=conv, sender=mod_pen, body=body)
