from datetime import timedelta
from functools import wraps

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView
from users.models import PenName, UserProfile

from .models import (
    Block,
    Follow,
    FollowRequest,
    Mute,
    Tag,
    TopicSubscription,
    has_block_between,
)


def _get_selected_pen(user):
    profile = UserProfile.objects.get(user=user)
    if not profile.selected_pen_name_id:
        raise Http404("No pen selected")
    return get_object_or_404(
        PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    )


def _is_disallowed(requester_pen, target_pen):
    return FollowRequest.objects.filter(
        requester=requester_pen,
        target=target_pen,
        status=FollowRequest.Status.DISALLOWED,
    ).exists()


def with_selected_pen(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen = _get_selected_pen(request.user)
        return view_func(request, actor_pen, *args, **kwargs)

    return wrapper


def _follow_button_response(
    request, target_pen, is_following=False, is_pending=False, fallback="/"
):
    if request.htmx:
        return render(
            request,
            "social/_follow_button.html",
            {"pen": target_pen, "is_following": is_following, "is_pending": is_pending},
        )
    return redirect(request.POST.get("next") or fallback)


def _block_button_response(request, target_pen, is_blocked, fallback="/"):
    if request.htmx:
        return render(
            request,
            "social/_block_button.html",
            {"pen": target_pen, "is_blocked": is_blocked},
        )
    return redirect(request.POST.get("next") or fallback)


def _mute_button_response(request, target_pen, is_muted, fallback="/"):
    if request.htmx:
        return render(
            request,
            "social/_mute_button.html",
            {"pen": target_pen, "is_muted": is_muted},
        )
    return redirect(request.POST.get("next") or fallback)


@login_required
@require_POST
@with_selected_pen
def follow_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)

    if has_block_between(actor_pen, target):
        raise Http404("Not available")

    if _is_disallowed(actor_pen, target):
        raise Http404("Disallowed")

    if actor_pen.pk == target.pk:
        raise PermissionDenied("Cannot follow self")

    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot follow own pen")

    if Follow.objects.filter(follower=actor_pen, following=target).exists():
        return _follow_button_response(
            request, target, is_following=True, fallback=target.get_absolute_url()
        )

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
            remaining = (
                existing.declined_at + timedelta(days=days) - timezone.now()
            ).days + 1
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
    target_pen = get_object_or_404(
        PenName, nickname=pen_slug, status=PenName.Status.ACTIVE
    )
    Follow.objects.filter(follower=actor_pen, following=target_pen).delete()
    FollowRequest.objects.filter(requester=actor_pen, target=target_pen).delete()
    if request.htmx:
        return render(
            request,
            "social/_follow_button.html",
            {"pen": target_pen, "is_following": False},
        )
    return redirect(request.POST.get("next") or "/")


@login_required
@require_POST
@with_selected_pen
def accept_request(request, actor_pen, request_id):
    follow_request = get_object_or_404(
        FollowRequest,
        pk=request_id,
        target=actor_pen,
        status=FollowRequest.Status.PENDING,
    )
    if follow_request.is_expired():
        follow_request.status = FollowRequest.Status.DECLINED
        follow_request.declined_at = follow_request.expires_at
        follow_request.save()
        raise Http404("Expired")
    follow_request.status = FollowRequest.Status.ACCEPTED
    follow_request.save()
    Follow.objects.get_or_create(follower=follow_request.requester, following=actor_pen)
    if request.htmx:
        return render(
            request,
            "social/_request_row.html",
            {"req": follow_request, "label": "Accepted"},
        )
    return redirect("social:follow_requests")


@login_required
@require_POST
@with_selected_pen
def decline_request(request, actor_pen, request_id):
    follow_request = get_object_or_404(
        FollowRequest,
        pk=request_id,
        target=actor_pen,
        status=FollowRequest.Status.PENDING,
    )
    follow_request.status = FollowRequest.Status.DECLINED
    follow_request.declined_at = timezone.now()
    follow_request.save()
    if request.htmx:
        return render(
            request,
            "social/_request_row.html",
            {"req": follow_request, "label": "Declined"},
        )
    return redirect("social:follow_requests")


@login_required
@require_POST
@with_selected_pen
def disallow_request(request, actor_pen, request_id):
    # DISALLOWED prevents further follow requests; public posts remain visible (distinct from Block which hides posts).
    # TODO: implement separate management UI user settings to manage DISALLOWED pen names.
    follow_request = get_object_or_404(FollowRequest, pk=request_id, target=actor_pen)
    follow_request.status = FollowRequest.Status.DISALLOWED
    follow_request.save()
    if request.htmx:
        return render(
            request,
            "social/_request_row.html",
            {"req": follow_request, "label": "Disallowed"},
        )
    return redirect("social:follow_requests")


@login_required
@require_POST
@with_selected_pen
def block_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)
    if actor_pen.pk == target.pk:
        raise PermissionDenied("Cannot block self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot block own pen")
    if has_block_between(actor_pen, target):
        return _block_button_response(
            request, target, is_blocked=True, fallback=target.get_absolute_url()
        )
    Block.objects.get_or_create(blocker=actor_pen, blocked=target)
    Follow.objects.filter(
        Q(follower=actor_pen, following=target)
        | Q(follower=target, following=actor_pen)
    ).delete()
    FollowRequest.objects.filter(
        Q(requester=actor_pen, target=target) | Q(requester=target, target=actor_pen)
    ).delete()
    return _block_button_response(
        request, target, is_blocked=True, fallback=target.get_absolute_url()
    )


@login_required
@require_POST
@with_selected_pen
def unblock_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)
    Block.objects.filter(blocker=actor_pen, blocked=target).delete()
    return _block_button_response(
        request, target, is_blocked=False, fallback=target.get_absolute_url()
    )


@login_required
@require_POST
@with_selected_pen
def mute_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)
    if actor_pen.pk == target.pk:
        raise PermissionDenied("Cannot mute self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot mute own pen")
    if has_block_between(actor_pen, target):
        raise Http404("Not available")
    Mute.objects.get_or_create(muter=actor_pen, muted=target)
    return _mute_button_response(
        request, target, is_muted=True, fallback=target.get_absolute_url()
    )


@login_required
@require_POST
@with_selected_pen
def unmute_pen(request, actor_pen, pen_slug):
    target = get_object_or_404(PenName, nickname=pen_slug, status=PenName.Status.ACTIVE)
    Mute.objects.filter(muter=actor_pen, muted=target).delete()
    return _mute_button_response(
        request, target, is_muted=False, fallback=target.get_absolute_url()
    )


class FollowRequestListView(LoginRequiredMixin, ListView):
    template_name = "social/follow_requests.html"
    context_object_name = "requests"

    def get_queryset(self):
        actor_pen = _get_selected_pen(self.request.user)
        return FollowRequest.objects.filter(
            target=actor_pen,
            status=FollowRequest.Status.PENDING,
            expires_at__gt=timezone.now(),
        ).select_related("requester")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen"] = _get_selected_pen(self.request.user)
        return context


class BlockListView(LoginRequiredMixin, ListView):
    template_name = "social/block_list.html"
    context_object_name = "blocks"

    def get_queryset(self):
        actor_pen = _get_selected_pen(self.request.user)
        return Block.objects.filter(blocker=actor_pen).select_related("blocked")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen"] = _get_selected_pen(self.request.user)
        return context


class MuteListView(LoginRequiredMixin, ListView):
    template_name = "social/mute_list.html"
    context_object_name = "mutes"

    def get_queryset(self):
        actor_pen = _get_selected_pen(self.request.user)
        return Mute.objects.filter(muter=actor_pen).select_related("muted")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen"] = _get_selected_pen(self.request.user)
        return context


@login_required
def settings_view(request):
    pen = _get_selected_pen(request.user)
    pending_count = FollowRequest.objects.filter(
        target=pen, status=FollowRequest.Status.PENDING, expires_at__gt=timezone.now()
    ).count()
    blocks = Block.objects.filter(blocker=pen).select_related("blocked")
    mutes = Mute.objects.filter(muter=pen).select_related("muted")
    return render(
        request,
        "social/settings.html",
        {
            "pen": pen,
            "pending_count": pending_count,
            "block_count": blocks.count(),
            "mute_count": mutes.count(),
            "blocks": blocks,
            "mutes": mutes,
        },
    )


class NotificationsView(LoginRequiredMixin, ListView):
    template_name = "social/notifications.html"
    context_object_name = "requests"

    def get_queryset(self):
        actor_pen = _get_selected_pen(self.request.user)
        return (
            FollowRequest.objects.filter(
                target=actor_pen,
                status=FollowRequest.Status.PENDING,
                expires_at__gt=timezone.now(),
            )
            .select_related("requester")
            .order_by("-created_at")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen"] = _get_selected_pen(self.request.user)
        context["pending_count"] = context["requests"].count()
        return context


def _tag_button_response(request, tag, is_subscribed, fallback="/"):
    if request.htmx:
        return render(
            request,
            "social/_tag_subscribe_button.html",
            {"tag": tag, "is_subscribed": is_subscribed},
        )
    return redirect(request.POST.get("next") or fallback)


# Explicit subscribe/unsubscribe to prevent race conditions on fast double-clicks.
@login_required
@require_POST
@with_selected_pen
def subscribe_tag(request, actor_pen, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.get_or_create(pen_name=actor_pen, tag=tag_obj)
    return _tag_button_response(
        request, tag_obj, True, fallback=f"/tags/{tag_obj.name}/"
    )


@login_required
@require_POST
@with_selected_pen
def unsubscribe_tag(request, actor_pen, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.filter(pen_name=actor_pen, tag=tag_obj).delete()
    return _tag_button_response(
        request, tag_obj, False, fallback=f"/tags/{tag_obj.name}/"
    )
