from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView
from users.models import PenName, UserProfile

from .models import Follow, FollowRequest, Tag, TopicSubscription


def _get_selected_pen(user):
    profile = UserProfile.objects.get(user=user)
    if not profile.selected_pen_name_id:
        raise Http404("No pen selected")
    return get_object_or_404(PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE)


def _is_disallowed(requester_pen, target_pen):
    return FollowRequest.objects.filter(
        requester=requester_pen, target=target_pen, status=FollowRequest.Status.DISALLOWED
    ).exists()


def with_selected_pen(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen = _get_selected_pen(request.user)
        return view_func(request, actor_pen, *args, **kwargs)

    return wrapper


def _follow_button_response(request, pen, is_following=False, is_pending=False, fallback="/"):
    if request.htmx:
        return render(request, "social/_follow_button.html", {"pen": pen, "is_following": is_following, "is_pending": is_pending})
    return redirect(request.POST.get("next") or fallback)


@login_required
@require_POST
@with_selected_pen
def follow_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)

    if _is_disallowed(actor_pen, target):
        raise Http404("Disallowed")

    if actor_pen.pk == target.pk:
        raise Http404("Cannot follow self")
    
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise Http404("Cannot follow own pen")

    if Follow.objects.filter(follower=actor_pen, following=target).exists():
        return _follow_button_response(request, target, is_following=True, fallback=target.get_absolute_url())

    if target.follow_privacy == PenName.FollowPrivacy.PUBLIC:
        Follow.objects.get_or_create(follower=actor_pen, following=target)
        return _follow_button_response(request, target, is_following=True)

    existing = FollowRequest.objects.filter(requester=actor_pen, target=target).first()
    if not existing:
        FollowRequest.objects.create(
            requester=actor_pen,
            target=target,
            status=FollowRequest.Status.PENDING,
            expires_at=timezone.now() + timedelta(days=15),
            attempt_count=1,
        )
        return _follow_button_response(request, target, is_pending=True)

    if existing.status == FollowRequest.Status.DISALLOWED:
        raise Http404("Disallowed")

    if existing.status == FollowRequest.Status.PENDING and existing.is_expired():
        existing.status = FollowRequest.Status.DECLINED
        existing.declined_at = existing.expires_at
        existing.save()

    if existing.status == FollowRequest.Status.PENDING:
        return _follow_button_response(request, target, is_pending=True)

    if existing.status == FollowRequest.Status.DECLINED:
        if existing.attempt_count > 3:
            raise Http404("Not allowed anymore")
        days = getattr(settings, "FOLLOW_BACKOFF_DAYS", 15) * existing.attempt_count
        if timezone.now() < existing.declined_at + timedelta(days=days):
            remaining = (existing.declined_at + timedelta(days=days) - timezone.now()).days + 1
            raise Http404(f"Please try again in {remaining} days")
        existing.status = FollowRequest.Status.PENDING
        existing.attempt_count += 1
        existing.created_at = timezone.now()
        existing.expires_at = timezone.now() + timedelta(days=15)
        existing.declined_at = None
        existing.save()
        return _follow_button_response(request, target, is_pending=True)

@login_required
@require_POST
@with_selected_pen
def unfollow_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)
    Follow.objects.filter(follower=actor_pen, following=target).delete()
    FollowRequest.objects.filter(requester=actor_pen, target=target).delete()
    if request.htmx:
        return render(request, "social/_follow_button.html", {"pen": target, "is_following": False})
    return redirect(request.POST.get("next") or "/")


@login_required
@require_POST
@with_selected_pen
def accept_request(request, actor_pen, request_id):
    fr = get_object_or_404(FollowRequest, pk=request_id, target=actor_pen, status=FollowRequest.Status.PENDING)
    if fr.is_expired():
        fr.status = FollowRequest.Status.DECLINED
        fr.declined_at = fr.expires_at
        fr.save()
        raise Http404("Expired")
    fr.status = FollowRequest.Status.ACCEPTED
    fr.save()
    Follow.objects.get_or_create(follower=fr.requester, following=actor_pen)
    if request.htmx:
        return render(request, "social/_request_row.html", {"req": fr, "label": "Accepted"})
    return redirect("social:follow_requests")


@login_required
@require_POST
@with_selected_pen
def decline_request(request, actor_pen, request_id):
    fr = get_object_or_404(FollowRequest, pk=request_id, target=actor_pen, status=FollowRequest.Status.PENDING)
    fr.status = FollowRequest.Status.DECLINED
    fr.declined_at = timezone.now()
    fr.save()
    if request.htmx:
        return render(request, "social/_request_row.html", {"req": fr, "label": "Declined"})
    return redirect("social:follow_requests")


@login_required
@require_POST
@with_selected_pen
def disallow_request(request, actor_pen, request_id):
    # TODO: implement separate management UI user settings to manage DISALLOWED pen names.
    fr = get_object_or_404(FollowRequest, pk=request_id, target=actor_pen)
    fr.status = FollowRequest.Status.DISALLOWED
    fr.save()
    if request.htmx:
        return render(request, "social/_request_row.html", {"req": fr, "label": "Disallowed"})
    return redirect("social:follow_requests")


class FollowRequestListView(LoginRequiredMixin, ListView):
    template_name = "social/follow_requests.html"
    context_object_name = "requests"

    def get_queryset(self):
        actor_pen = _get_selected_pen(self.request.user)
        return FollowRequest.objects.filter(
            target=actor_pen, status=FollowRequest.Status.PENDING, expires_at__gt=timezone.now()
        ).select_related("requester")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen"] = _get_selected_pen(self.request.user)
        return context


def _tag_button_response(request, tag, is_subscribed, fallback="/"):
    if request.htmx:
        return render(request, "social/_tag_subscribe_button.html", {"tag": tag, "is_subscribed": is_subscribed})
    return redirect(request.POST.get("next") or fallback)


# Explicit subscribe/unsubscribe to prevent race conditions on fast double-clicks.
@login_required
@require_POST
@with_selected_pen
def subscribe_tag(request, actor_pen, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.get_or_create(pen_name=actor_pen, tag=tag_obj)
    return _tag_button_response(request, tag_obj, True, fallback=f"/tags/{tag_obj.name}/")


@login_required
@require_POST
@with_selected_pen
def unsubscribe_tag(request, actor_pen, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.filter(pen_name=actor_pen, tag=tag_obj).delete()
    return _tag_button_response(request, tag_obj, False, fallback=f"/tags/{tag_obj.name}/")
