import json
import logging

import nh3
from blogging_platform.utils import get_active_pen_name, require_pen_name
from blogging_services.models import Post
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.core.exceptions import ValidationError
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.views.decorators.http import require_http_methods
from django_ratelimit.decorators import ratelimit
from social.models import has_block_between
from users.models import PenName, SecurityLog

from moderation.forms import ReportForm
from moderation.models import ModerationSettings, PostView, Report, ReportNotification
from moderation.services import (
    REPORT_TARGET_REGISTRY,
    bayesian_ratio,
    estimate_reading_time,
    should_auto_queue,
)

logger = logging.getLogger(__name__)


def _get_or_404_by_id(model, target_id, *, select_related=None):
    try:
        queryset = model.objects.all()
        if select_related:
            queryset = queryset.select_related(select_related)
        return queryset.get(id=target_id)
    except (model.DoesNotExist, ValueError, ValidationError):
        raise Http404("Target not found")


def _resolve_report_target(target_type, target_id):
    if target_type == Report.TargetType.COMMENT:
        # TODO(comments): enable after Comment model lands
        raise Http404("Comments not yet supported")
    try:
        target_config = REPORT_TARGET_REGISTRY[target_type]
    except KeyError:
        raise Http404("Invalid target") from None
    return _get_or_404_by_id(
        target_config["model_class"],
        target_id,
        select_related=target_config["select_related_field"],
    )


@login_required
@require_pen_name
@ratelimit(key="user", rate="10/d", method="POST", block=True)
@ratelimit(key="ip", rate="30/d", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def report_target(request, actor_pen_name, target_type, target_id):
    target_object = _resolve_report_target(target_type, target_id)
    block_pen_attribute = REPORT_TARGET_REGISTRY[target_type]["block_pen_attribute"]
    if block_pen_attribute == "self":
        block_pen_name = target_object
    elif block_pen_attribute is None:
        block_pen_name = None
    else:
        block_pen_name = getattr(target_object, block_pen_attribute)

    if block_pen_name and has_block_between(actor_pen_name, block_pen_name):
        raise Http404("Not available")

    target_snapshot = ""
    target_html = ""
    target_url = request.GET.get("next") or request.POST.get("target_url") or ""
    if target_type == Report.TargetType.POST:
        target_snapshot = nh3.clean(
            f"{target_object.title}\n{target_object.description}\n{target_object.content}"[
                :2000
            ]
        )
        # sanitized HTML for reporter preview — use model's sanitizer, not raw content
        content_field = Post._meta.get_field("content")
        target_html = f"<h3>{nh3.clean(target_object.title)}</h3><p><em>{nh3.clean(target_object.description)}</em></p>{content_field.sanitize(target_object.content or '')}"
        target_url = target_url or target_object.get_absolute_url()
    elif target_type == Report.TargetType.CONVERSATION:
        source_text = getattr(target_object, "subject", "")[:500]
        target_snapshot = nh3.clean(source_text)
        target_html = f"<p>{nh3.clean(source_text)}</p>"
    elif target_type == Report.TargetType.PEN_NAME:
        source_text = getattr(target_object, "bio", "")[:500]
        target_snapshot = nh3.clean(source_text)
        target_html = f"<p>{nh3.clean(source_text)}</p>"

    existing_report = Report.objects.filter(
        reporter=actor_pen_name,
        target_type=target_type,
        target_id=str(target_id),
        status=Report.Status.PENDING,
    ).first()
    already_reported = existing_report is not None

    if request.method == "POST":
        if already_reported:
            messages.error(
                request,
                "You have already reported this. Please wait until the report is solved.",
            )
            # re-render form disabled
            report_form = ReportForm(initial={"target_url": target_url})
            return render(
                request,
                "moderation/report_form.html",
                {
                    "form": report_form,
                    "target_type": target_type,
                    "target_id": target_id,
                    "target_snapshot": target_snapshot,
                    "target_html": target_html,
                    "target_url": target_url,
                    "target_obj": target_object,
                    "already_reported": True,
                    "existing_report": existing_report,
                },
            )
        report_form = ReportForm(request.POST)
        if report_form.is_valid():
            reason_text = report_form.cleaned_data["reason"]
            submitted_target_url = report_form.cleaned_data["target_url"] or target_url
            if Report.objects.filter(
                reporter=actor_pen_name,
                target_type=target_type,
                target_id=str(target_id),
                status=Report.Status.PENDING,
            ).exists():
                messages.error(
                    request,
                    "You have already reported this. Please wait until the report is solved.",
                )
                return redirect(submitted_target_url or "/")
            Report.objects.create(
                reporter=actor_pen_name,
                target_type=target_type,
                target_id=str(target_id),
                target_url=submitted_target_url[:512],
                target_snapshot=target_snapshot[:2000],
                reason=reason_text[:2000],
                status=Report.Status.PENDING,
            )
            SecurityLog.objects.create(
                actor=request.user,
                target_user=request.user,
                pen_name=actor_pen_name,
                action="report_created",
                reason=f"{target_type}:{target_id} {reason_text[:100]}",
                target_url=(submitted_target_url or target_url)[:512],
            )
            # auto-queue check for posts
            if target_type == Report.TargetType.POST:
                post_text = f"{target_object.title} {target_object.description} {target_object.content}"
                if should_auto_queue(post_text, target_object.pen_name):
                    if target_object.visibility != Post.Visibility.PENDING_REVIEW:
                        target_object.visibility = Post.Visibility.PENDING_REVIEW
                        target_object.save(update_fields=["visibility"])
                        if not Report.objects.filter(
                            target_type=Report.TargetType.POST,
                            target_id=str(target_id),
                            auto_flagged=True,
                            status=Report.Status.PENDING,
                        ).exists():
                            Report.objects.create(
                                reporter=actor_pen_name,
                                target_type=target_type,
                                target_id=str(target_id),
                                target_url=submitted_target_url[:512],
                                target_snapshot=target_snapshot[:2000],
                                reason="auto_flagged: word-list triggered",
                                status=Report.Status.PENDING,
                                auto_flagged=True,
                            )
                try:
                    hide_ratio = bayesian_ratio(target_object)
                    moderation_settings = ModerationSettings.get_solo()
                    reporter_count = (
                        Report.objects.filter(
                            target_type=Report.TargetType.POST,
                            target_id=str(target_id),
                            status=Report.Status.PENDING,
                        )
                        .values("reporter")
                        .distinct()
                        .count()
                    )
                    if (
                        reporter_count >= 3
                        and hide_ratio > moderation_settings.threshold
                    ):
                        if target_object.visibility != Post.Visibility.PENDING_REVIEW:
                            target_object.visibility = Post.Visibility.PENDING_REVIEW
                            target_object.save(update_fields=["visibility"])
                except Exception:
                    logger.exception("Bayesian auto-hide failed for post %s", target_id)
            messages.success(request, "Report submitted. Moderators will review.")
            return redirect(submitted_target_url or "/")
    else:
        report_form = ReportForm(initial={"target_url": target_url})

    return render(
        request,
        "moderation/report_form.html",
        {
            "form": report_form,
            "target_type": target_type,
            "target_id": target_id,
            "target_snapshot": target_snapshot,
            "target_html": target_html,
            "target_url": target_url,
            "target_obj": target_object,
            "already_reported": already_reported,
            "existing_report": existing_report if already_reported else None,
        },
    )


@require_http_methods(["POST", "GET"])
def view_beacon(request, post_id):
    """Beacon for dwell time. POST with JSON {dwell, is_noscript}. Also supports GET noscript pixel."""
    if request.method == "GET" and request.GET.get("noscript") == "1":
        active_pen_name = (
            get_active_pen_name(request.user) if request.user.is_authenticated else None
        )
        if active_pen_name:
            try:
                viewed_post = Post.objects.get(id=post_id)
                noscript_cache_key = f"beacon:noscript:{active_pen_name.id}:{post_id}"
                if not cache.get(noscript_cache_key):
                    PostView.objects.update_or_create(
                        pen_name=active_pen_name,
                        post=viewed_post,
                        defaults={"dwell_seconds": 0, "is_noscript": True},
                    )
                    cache.set(noscript_cache_key, True, 3600)
            except (Post.DoesNotExist, ValueError, ValidationError):
                pass
        transparent_pixel = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        return HttpResponse(transparent_pixel, content_type="image/gif")

    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({"ok": True})

    active_pen_name = get_active_pen_name(request.user)
    if not active_pen_name:
        return JsonResponse({"ok": True})

    try:
        viewed_post = Post.objects.get(id=post_id)
    except (Post.DoesNotExist, ValueError, ValidationError):
        raise Http404

    rate_limit_cache_key = f"beacon:ratelimit:{active_pen_name.id}"
    beacon_request_count = cache.get(rate_limit_cache_key, 0)
    if beacon_request_count > 120:
        return JsonResponse({"ok": False, "rate_limited": True}, status=429)
    cache.set(rate_limit_cache_key, beacon_request_count + 1, 60)

    try:
        request_payload = json.loads(request.body or "{}")
        dwell_seconds = int(request_payload.get("dwell", 0))
    except Exception:
        dwell_seconds = 0
    is_noscript = bool(request_payload.get("is_noscript"))

    reading_time_seconds = estimate_reading_time(viewed_post.content)
    dwell_seconds = max(0, min(dwell_seconds, 2 * reading_time_seconds))

    post_view, was_created = PostView.objects.get_or_create(
        pen_name=active_pen_name,
        post=viewed_post,
        defaults={"dwell_seconds": dwell_seconds, "is_noscript": is_noscript},
    )
    if not was_created:
        if dwell_seconds > post_view.dwell_seconds:
            post_view.dwell_seconds = dwell_seconds
            post_view.is_noscript = is_noscript
            post_view.save(update_fields=["dwell_seconds", "is_noscript", "updated_at"])
    cache.set(
        f"beacon:dwell:{active_pen_name.id}:{post_id}", post_view.dwell_seconds, 3600
    )
    return JsonResponse({"ok": True, "dwell": post_view.dwell_seconds})


def _enrich_report_target(report):
    target_title = ""
    target_author = ""
    target_link = ""
    if report.target_type == Report.TargetType.POST:
        try:
            reported_post = Post.objects.select_related("pen_name").get(
                id=report.target_id
            )
            target_title = reported_post.title
            target_author = reported_post.pen_name.nickname
            if reported_post.visibility == Post.Visibility.PENDING_REVIEW:
                target_link = ""
            else:
                target_link = reported_post.get_absolute_url()
        except (Post.DoesNotExist, ValueError, ValidationError):
            target_title = f"post #{str(report.target_id)[:8]}"
            target_link = ""
    elif report.target_type == Report.TargetType.PEN_NAME:
        try:
            reported_pen_name = PenName.objects.get(id=report.target_id)
            target_title = reported_pen_name.nickname
            target_author = reported_pen_name.nickname
            target_link = reported_pen_name.get_absolute_url()
        except (PenName.DoesNotExist, ValueError, ValidationError):
            target_title = f"pen #{str(report.target_id)[:8]}"
            target_link = ""
    elif report.target_type == Report.TargetType.CONVERSATION:
        target_title = f"conversation #{str(report.target_id)[:8]}"
        target_link = ""
    else:
        target_title = f"{report.target_type} #{str(report.target_id)[:8]}"
    return target_title, target_author, target_link


@login_required
@require_pen_name
def my_reports(request, actor_pen_name):
    reports_queryset = Report.objects.filter(reporter=actor_pen_name).order_by(
        "-created_at"
    )[:50]
    notifications_queryset = (
        ReportNotification.objects.filter(pen_name=actor_pen_name)
        .select_related("report")
        .order_by("-created_at")[:20]
    )
    ReportNotification.objects.filter(pen_name=actor_pen_name, is_read=False).update(
        is_read=True
    )

    def enrich_reports(reports_queryset):
        enriched_reports = []
        for report in reports_queryset:
            target_title, target_author, target_link = _enrich_report_target(report)
            enriched_reports.append(
                {
                    "report": report,
                    "title": target_title,
                    "author": target_author,
                    "link": target_link,
                }
            )
        return enriched_reports

    reports = enrich_reports(reports_queryset)
    notifications = []
    for notification in notifications_queryset:
        notification_report = notification.report
        notification_title, notification_author, notification_link = (
            _enrich_report_target(notification_report)
        )
        notifications.append(
            {
                "notification": notification,
                "report": notification_report,
                "title": notification_title,
                "author": notification_author,
                "link": notification_link,
            }
        )

    return render(
        request,
        "moderation/my_reports.html",
        {"reports": reports, "notifications": notifications, "actor": actor_pen_name},
    )
