import json

import nh3
from blogging_platform.utils import get_active_pen_name, pen_required
from blogging_services.models import Post
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import redirect, render
from django.urls import reverse
from django.views.decorators.http import require_http_methods
from django_ratelimit.decorators import ratelimit
from social.models import Conversation, has_block_between
from users.models import PenName, SecurityLog

from moderation.forms import ReportForm
from moderation.models import ModerationSettings, PostView, Report, ReportNotification
from moderation.services import bayesian_ratio, estimate_reading_time, should_auto_queue


def _get_target_pen(target_type, target_id):
    if target_type == Report.TargetType.POST:
        try:
            post = Post.objects.select_related("pen_name").get(id=target_id)
            return post.pen_name, post
        except Post.DoesNotExist:
            raise Http404("Target not found")
    if target_type == Report.TargetType.CONVERSATION:
        try:
            conv = Conversation.objects.get(id=target_id)
            return None, conv
        except Conversation.DoesNotExist:
            raise Http404("Target not found")
    if target_type == Report.TargetType.PEN_NAME:
        try:
            pen = PenName.objects.get(id=target_id)
            return pen, pen
        except PenName.DoesNotExist:
            raise Http404("Target not found")
    if target_type == Report.TargetType.COMMENT:
        # TODO(comments): enable after Comment model lands
        raise Http404("Comments not yet supported")
    raise Http404("Invalid target")


@login_required
@pen_required
@ratelimit(key="user", rate="10/d", method="POST", block=True)
@ratelimit(key="ip", rate="30/d", method="POST", block=True)
@require_http_methods(["GET", "POST"])
def report_target(request, target_type, target_id):
    actor = get_active_pen_name(request.user)
    if not actor:
        messages.info(request, "Select or create a pen name before reporting.")
        create_url = reverse("create_pen_name")
        return redirect(f"{create_url}?next={request.path}")
    # validate target_type
    if target_type not in dict(Report.TargetType.choices):
        raise Http404("Invalid target type")
    if target_type == Report.TargetType.COMMENT:
        raise Http404("Comments not yet supported — TODO")

    target_pen, target_obj = _get_target_pen(target_type, target_id)

    # block check 404 both ways if target is pen/post's pen
    if target_pen and has_block_between(actor, target_pen):
        raise Http404("Not available")

    # also block if reporter blocked by target pen
    # already covered by has_block_between

    target_snapshot = ""
    target_html = ""
    target_url = request.GET.get("next") or request.POST.get("target_url") or ""
    if target_type == Report.TargetType.POST:
        # plaintext for queue/audit
        target_snapshot = nh3.clean(
            f"{target_obj.title}\n{target_obj.description}\n{target_obj.content}"[:2000]
        )
        # sanitized HTML for reporter preview — use model's sanitizer, not raw content
        field = Post._meta.get_field("content")
        target_html = f"<h3>{nh3.clean(target_obj.title)}</h3><p><em>{nh3.clean(target_obj.description)}</em></p>{field.sanitize(target_obj.content or '')}"
        target_url = target_url or target_obj.get_absolute_url()
    elif target_type == Report.TargetType.CONVERSATION:
        raw = getattr(target_obj, "subject", "")[:500]
        target_snapshot = nh3.clean(raw)
        target_html = f"<p>{nh3.clean(raw)}</p>"
    elif target_type == Report.TargetType.PEN_NAME:
        raw = getattr(target_obj, "bio", "")[:500]
        target_snapshot = nh3.clean(raw)
        target_html = f"<p>{nh3.clean(raw)}</p>"

    existing = Report.objects.filter(
        reporter=actor,
        target_type=target_type,
        target_id=str(target_id),
        status=Report.Status.PENDING,
    ).first()
    already_reported = existing is not None

    if request.method == "POST":
        if already_reported:
            messages.error(
                request,
                "You have already reported this. Please wait until the report is solved.",
            )
            # re-render form disabled
            form = ReportForm(initial={"target_url": target_url})
            return render(
                request,
                "moderation/report_form.html",
                {
                    "form": form,
                    "target_type": target_type,
                    "target_id": target_id,
                    "target_snapshot": target_snapshot,
                    "target_html": target_html,
                    "target_url": target_url,
                    "target_obj": target_obj,
                    "already_reported": True,
                    "existing_report": existing,
                },
            )
        form = ReportForm(request.POST)
        if form.is_valid():
            reason = form.cleaned_data["reason"]
            t_url = form.cleaned_data["target_url"] or target_url
            # race check again
            if Report.objects.filter(
                reporter=actor,
                target_type=target_type,
                target_id=str(target_id),
                status=Report.Status.PENDING,
            ).exists():
                messages.error(
                    request,
                    "You have already reported this. Please wait until the report is solved.",
                )
                return redirect(t_url or "/")
            Report.objects.create(
                reporter=actor,
                target_type=target_type,
                target_id=str(target_id),
                target_url=t_url[:512],
                target_snapshot=target_snapshot[:2000],
                reason=reason[:2000],
                status=Report.Status.PENDING,
            )
            SecurityLog.objects.create(
                actor=request.user,
                target_user=request.user,
                pen_name=actor,
                action="report_created",
                reason=f"{target_type}:{target_id} {reason[:100]}",
                target_url=(t_url or target_url)[:512],
            )
            # auto-queue check for posts
            if target_type == Report.TargetType.POST:
                text = (
                    f"{target_obj.title} {target_obj.description} {target_obj.content}"
                )
                if should_auto_queue(text, target_obj.pen_name):
                    # hide if not already hidden
                    if target_obj.visibility != Post.Visibility.PENDING_REVIEW:
                        target_obj.visibility = Post.Visibility.PENDING_REVIEW
                        target_obj.save(update_fields=["visibility"])
                        # create auto_flagged report if not exists
                        if not Report.objects.filter(
                            target_type=Report.TargetType.POST,
                            target_id=str(target_id),
                            auto_flagged=True,
                            status=Report.Status.PENDING,
                        ).exists():
                            Report.objects.create(
                                reporter=actor,
                                target_type=target_type,
                                target_id=str(target_id),
                                target_url=t_url[:512],
                                target_snapshot=target_snapshot[:2000],
                                reason="auto_flagged: word-list triggered",
                                status=Report.Status.PENDING,
                                auto_flagged=True,
                            )
                try:
                    ratio = bayesian_ratio(target_obj)
                    s = ModerationSettings.get_solo()
                    reporters = (
                        Report.objects.filter(
                            target_type=Report.TargetType.POST,
                            target_id=str(target_id),
                            status=Report.Status.PENDING,
                        )
                        .values("reporter")
                        .distinct()
                        .count()
                    )
                    if reporters >= 3 and ratio > s.threshold:
                        if target_obj.visibility != Post.Visibility.PENDING_REVIEW:
                            target_obj.visibility = Post.Visibility.PENDING_REVIEW
                            target_obj.save(update_fields=["visibility"])
                except Exception:
                    pass
            messages.success(request, "Report submitted. Moderators will review.")
            return redirect(t_url or "/")
    else:
        form = ReportForm(initial={"target_url": target_url})

    return render(
        request,
        "moderation/report_form.html",
        {
            "form": form,
            "target_type": target_type,
            "target_id": target_id,
            "target_snapshot": target_snapshot,
            "target_html": target_html,
            "target_url": target_url,
            "target_obj": target_obj,
            "already_reported": already_reported,
            "existing_report": existing if already_reported else None,
        },
    )


@require_http_methods(["POST", "GET"])
def view_beacon(request, post_id):
    """Beacon for dwell time. POST with JSON {dwell, is_noscript}. Also supports GET noscript pixel."""
    if request.method == "GET" and request.GET.get("noscript") == "1":
        pen = (
            get_active_pen_name(request.user) if request.user.is_authenticated else None
        )
        if pen:
            try:
                post = Post.objects.get(id=post_id)
                cache_key = f"beacon:noscript:{pen.id}:{post_id}"
                if not cache.get(cache_key):
                    PostView.objects.update_or_create(
                        pen_name=pen,
                        post=post,
                        defaults={"dwell_seconds": 0, "is_noscript": True},
                    )
                    cache.set(cache_key, True, 3600)
            except Post.DoesNotExist:
                pass
        gif = b"GIF89a\x01\x00\x01\x00\x80\x00\x00\x00\x00\x00\x00\x00\x00!\xf9\x04\x01\x00\x00\x00\x00,\x00\x00\x00\x00\x01\x00\x01\x00\x00\x02\x02D\x01\x00;"
        return HttpResponse(gif, content_type="image/gif")

    if request.method != "POST":
        return JsonResponse({"error": "POST required"}, status=405)

    if not request.user.is_authenticated:
        return JsonResponse({"ok": True})

    pen = get_active_pen_name(request.user)
    if not pen:
        return JsonResponse({"ok": True})

    try:
        post = Post.objects.get(id=post_id)
    except Post.DoesNotExist:
        raise Http404

    cache_key = f"beacon:ratelimit:{pen.id}"
    cnt = cache.get(cache_key, 0)
    if cnt > 120:
        return JsonResponse({"ok": False, "rate_limited": True}, status=429)
    cache.set(cache_key, cnt + 1, 60)

    try:
        data = json.loads(request.body or "{}")
        dwell = int(data.get("dwell", 0))
    except Exception:
        dwell = 0
    is_noscript = bool(data.get("is_noscript"))

    reading = estimate_reading_time(post.content)
    dwell = max(0, min(dwell, 2 * reading))

    obj, created = PostView.objects.get_or_create(
        pen_name=pen,
        post=post,
        defaults={"dwell_seconds": dwell, "is_noscript": is_noscript},
    )
    if not created:
        if dwell > obj.dwell_seconds:
            obj.dwell_seconds = dwell
            obj.is_noscript = is_noscript
            obj.save(update_fields=["dwell_seconds", "is_noscript", "updated_at"])
    # cache max for quick bayesian
    cache.set(f"beacon:dwell:{pen.id}:{post_id}", obj.dwell_seconds, 3600)
    return JsonResponse({"ok": True, "dwell": obj.dwell_seconds})


@login_required
@pen_required
def my_reports(request):
    actor = get_active_pen_name(request.user)
    if not actor:
        messages.info(request, "Select or create a pen name to view your reports.")
        return redirect(f"{reverse('create_pen_name')}?next={request.path}")
    reports_qs = Report.objects.filter(reporter=actor).order_by("-created_at")[:50]
    notifications_qs = (
        ReportNotification.objects.filter(pen_name=actor)
        .select_related("report")
        .order_by("-created_at")[:20]
    )
    ReportNotification.objects.filter(pen_name=actor, is_read=False).update(
        is_read=True
    )

    def enrich_reports(qs):
        out = []
        for r in qs:
            target_title = ""
            target_author = ""
            target_link = ""
            if r.target_type == Report.TargetType.POST:
                try:
                    post = Post.objects.select_related("pen_name").get(id=r.target_id)
                    target_title = post.title
                    target_author = post.pen_name.nickname
                    if post.visibility == Post.Visibility.PENDING_REVIEW:
                        target_link = ""
                    else:
                        target_link = post.get_absolute_url()
                except Post.DoesNotExist:
                    target_title = f"post #{str(r.target_id)[:8]}"
                    target_link = ""
            elif r.target_type == Report.TargetType.PEN_NAME:
                try:
                    pen = PenName.objects.get(id=r.target_id)
                    target_title = pen.nickname
                    target_author = pen.nickname
                    target_link = f"/{pen.nickname}/"
                except PenName.DoesNotExist:
                    target_title = f"pen #{str(r.target_id)[:8]}"
                    target_link = ""
            elif r.target_type == Report.TargetType.CONVERSATION:
                target_title = f"conversation #{str(r.target_id)[:8]}"
                target_link = ""
            else:
                target_title = f"{r.target_type} #{str(r.target_id)[:8]}"
            out.append(
                {
                    "report": r,
                    "title": target_title,
                    "author": target_author,
                    "link": target_link,
                }
            )
        return out

    reports = enrich_reports(reports_qs)
    # enrich notifications similarly, reusing report enrichment via report
    notifications = []
    for n in notifications_qs:
        r = n.report
        title = ""
        author = ""
        link = ""
        if r.target_type == Report.TargetType.POST:
            try:
                post = Post.objects.select_related("pen_name").get(id=r.target_id)
                title = post.title
                author = post.pen_name.nickname
                if post.visibility == Post.Visibility.PENDING_REVIEW:
                    link = ""
                else:
                    link = post.get_absolute_url()
            except Post.DoesNotExist:
                title = f"post #{str(r.target_id)[:8]}"
                link = ""
        elif r.target_type == Report.TargetType.PEN_NAME:
            try:
                pen = PenName.objects.get(id=r.target_id)
                title = pen.nickname
                author = pen.nickname
                link = f"/{pen.nickname}/"
            except PenName.DoesNotExist:
                title = f"pen #{str(r.target_id)[:8]}"
                link = ""
        else:
            title = f"{r.target_type} #{str(r.target_id)[:8]}"
            link = ""
        notifications.append(
            {
                "notification": n,
                "report": r,
                "title": title,
                "author": author,
                "link": link,
            }
        )

    return render(
        request,
        "moderation/my_reports.html",
        {"reports": reports, "notifications": notifications, "actor": actor},
    )
