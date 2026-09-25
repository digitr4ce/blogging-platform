import difflib
import re

import nh3

from blogging_services.models import Post
from moderation.detectors import censor_score
from moderation.models import ModerationSettings, PenNameReputation, PostView, Report
from social.models import Conversation, ConversationParticipant, Follow, Message
from users.models import PenName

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
    return {w for w in _tokenize(text) if w not in _STOPWORDS}


def estimate_reading_time(content: str) -> int:
    words = len(re.findall(r"\w+", nh3.clean(content or "")))
    # 200 wpm, floor 30s
    secs = max(30, int(words / 200 * 60))
    return secs


def _shingles(text: str, n=3) -> set[str]:
    tokens = _tokenize(text)
    if len(tokens) < n:
        return {" ".join(tokens)} if tokens else set()
    return {" ".join(tokens[i : i + n]) for i in range(len(tokens) - n + 1)}


def is_high_quality_comment(comment_text: str, post_content: str) -> tuple[bool, str]:
    """Return (is_high_quality, reason). Deterministic, no ML."""
    if comment_text is None:
        return False, "empty"
    raw = comment_text.strip()
    if not (40 <= len(raw) <= 2000):
        return False, f"length {len(raw)} not in [40,2000]"
    words = re.findall(r"\w+", raw)
    if len(words) < 8:
        return False, f"only {len(words)} words <8"
    uniq = len({w.lower() for w in words})
    if uniq / max(1, len(words)) < 0.4:
        return False, "low lexical diversity"
    # repeated char / low entropy
    if re.search(r"(.)\1{4,}", raw):
        return False, "repeated chars"
    # normalize for copy checks
    norm_comment = nh3.clean(raw).lower()
    norm_post = nh3.clean(post_content or "").lower()
    # substring copy
    if len(norm_comment) > 30 and norm_comment in norm_post:
        # if comment is substring covering >50% of comment
        if len(norm_comment) > 30:
            return False, "verbatim copy of post"
    # substring covering >50% of comment length inside post
    # check if >50% of comment char length appears as contiguous substring in post
    # use simple ratio: longest common substring via difflib
    if len(norm_comment) > 30 and len(norm_post) > 30:
        # quick check: comment words all inside post
        # if comment is largely copied, jaccard shingles will catch below
        pass
    # difflib ratio
    if norm_comment and norm_post:
        ratio = difflib.SequenceMatcher(None, norm_comment, norm_post).ratio()
        if ratio > 0.80:
            return False, f"too similar to post ({ratio:.2f})"
        sh_c = _shingles(norm_comment, 3)
        sh_p = _shingles(norm_post, 3)
        if sh_c and sh_p:
            inter = len(sh_c & sh_p)
            union = len(sh_c | sh_p)
            jacc = inter / union if union else 0
            if jacc > 0.80:
                return False, f"shingle overlap {jacc:.2f} >0.80"
            # novelty: at least 30% novel 3-grams
            if len(sh_c) > 0 and (len(sh_c - sh_p) / len(sh_c)) < 0.30:
                return False, "not novel (paraphrased copy)"
    # on-topic
    c_set = _word_set(norm_comment)
    p_set = _word_set(norm_post)
    if p_set:
        jacc_words = len(c_set & p_set) / len(c_set | p_set) if (c_set | p_set) else 0
        # fallback for short posts
        post_word_count = len(re.findall(r"\w+", norm_post))
        if post_word_count < 50:
            # short post, length already validated, consider on-topic
            pass
        else:
            if jacc_words < 0.15:
                # check tag/rare token: at least one shared word longer than 5 chars
                shared_long = any(len(w) > 5 for w in (c_set & p_set))
                if not shared_long:
                    return False, f"off-topic jaccard {jacc_words:.2f} <0.15"
    return True, "ok"


def get_reputation(pen_name) -> PenNameReputation:
    obj, _ = PenNameReputation.objects.get_or_create(pen_name=pen_name)
    return obj


def bayesian_ratio(post) -> float:
    s = ModerationSettings.get_solo()
    # interacting: dwell qualified + high-quality comment authors (TODO comment model) + followers
    # For now, only PostView dwell + Follow; comment part returns 0 until Comment exists
    reading = estimate_reading_time(getattr(post, "content", "") or "")
    dwell_needed = reading * s.dwell_fraction
    interacting_ids = set()
    # PostView dwell qualified, exclude noscript
    for pv in PostView.objects.filter(post=post, is_noscript=False).values(
        "pen_name_id", "dwell_seconds"
    ):
        if pv["dwell_seconds"] >= dwell_needed:
            interacting_ids.add(pv["pen_name_id"])
    follower_ids = set(
        Follow.objects.filter(following=post.pen_name).values_list(
            "follower_id", flat=True
        )
    )
    interacting_ids |= follower_ids

    # windowed: only last 30d of PostView considered for interacting
    # we already have full set; if you want windowing, filter viewed_at__gte=now-30d above

    windowed = len(interacting_ids)
    if windowed < s.min_interactions:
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
        return (0 + s.alpha) / (windowed + s.alpha + s.beta)
    return (reporters + s.alpha) / (windowed + s.alpha + s.beta)


def should_auto_queue(text: str, pen_name) -> bool:
    s = ModerationSettings.get_solo()
    rep = get_reputation(pen_name).score
    score = censor_score(text) * (1.2 - rep * 0.5)
    return score > s.base_censor_threshold


def update_reputation_on_moderation(pen_name, approved: bool):
    rep = get_reputation(pen_name)
    if approved:
        rep.score = min(1.0, rep.score + 0.02)
    else:
        rep.score = max(0.0, rep.score - 0.15)
    rep.save(update_fields=["score"])
    return rep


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
