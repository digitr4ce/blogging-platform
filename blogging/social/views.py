from datetime import timedelta

from blogging_platform.utils import render_htmx_or_redirect
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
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
from .utils import SelectedPenNameMixin, is_disallowed, with_selected_pen_name


@login_required
@require_POST
@with_selected_pen_name
def follow_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )

    if has_block_between(actor_pen_name, target):
        raise Http404("Not available")

    if is_disallowed(actor_pen_name, target):
        raise PermissionDenied("Follow requests disallowed")

    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot follow self")

    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot follow own pen_name")

    if Follow.objects.filter(follower=actor_pen_name, following=target).exists():
        return render_htmx_or_redirect(
            request,
            "social/_follow_button.html",
            {"pen_name": target, "is_following": True},
            fallback=target.get_absolute_url(),
        )

    if target.follow_privacy == PenName.FollowPrivacy.PUBLIC:
        Follow.objects.get_or_create(follower=actor_pen_name, following=target)
        return render_htmx_or_redirect(
            request,
            "social/_follow_button.html",
            {"pen_name": target, "is_following": True},
            fallback="/",
        )

    existing = FollowRequest.objects.filter(
        requester=actor_pen_name, target=target
    ).first()
    if not existing:
        FollowRequest.objects.create(
            requester=actor_pen_name,
            target=target,
            status=FollowRequest.Status.PENDING,
            expires_at=timezone.now() + timedelta(days=15),
            attempt_count=1,
        )
        return render_htmx_or_redirect(
            request,
            "social/_follow_button.html",
            {"pen_name": target, "is_pending": True},
            fallback="/",
        )

    if existing.status == FollowRequest.Status.DISALLOWED:
        raise PermissionDenied("Follow requests disallowed")

    if existing.status == FollowRequest.Status.PENDING and existing.is_expired():
        existing.status = FollowRequest.Status.DECLINED
        existing.declined_at = existing.expires_at
        existing.save()

    if existing.status == FollowRequest.Status.PENDING:
        return render_htmx_or_redirect(
            request,
            "social/_follow_button.html",
            {"pen_name": target, "is_pending": True},
            fallback="/",
        )

    if existing.status == FollowRequest.Status.DECLINED:
        if existing.attempt_count > 3:
            raise PermissionDenied("Not allowed anymore")
        days = getattr(settings, "FOLLOW_BACKOFF_DAYS", 15) * existing.attempt_count
        if timezone.now() < existing.declined_at + timedelta(days=days):
            remaining = (
                existing.declined_at + timedelta(days=days) - timezone.now()
            ).days + 1
            raise PermissionDenied(f"Please try again in {remaining} days")
        existing.status = FollowRequest.Status.PENDING
        existing.attempt_count += 1
        existing.created_at = timezone.now()
        existing.expires_at = timezone.now() + timedelta(days=15)
        existing.declined_at = None
        existing.save()
        return render_htmx_or_redirect(
            request,
            "social/_follow_button.html",
            {"pen_name": target, "is_pending": True},
            fallback="/",
        )


@login_required
@require_POST
@with_selected_pen_name
def unfollow_pen_name(request, actor_pen_name, pen_name_slug):
    target_pen_name = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    Follow.objects.filter(follower=actor_pen_name, following=target_pen_name).delete()
    FollowRequest.objects.filter(
        requester=actor_pen_name, target=target_pen_name
    ).delete()
    return render_htmx_or_redirect(
        request,
        "social/_follow_button.html",
        {"pen_name": target_pen_name, "is_following": False},
        fallback="/",
    )


@login_required
@require_POST
@with_selected_pen_name
def accept_request(request, actor_pen_name, request_id):
    follow_request = get_object_or_404(
        FollowRequest,
        pk=request_id,
        target=actor_pen_name,
        status=FollowRequest.Status.PENDING,
    )
    if follow_request.is_expired():
        follow_request.status = FollowRequest.Status.DECLINED
        follow_request.declined_at = follow_request.expires_at
        follow_request.save()
        raise Http404("Expired")
    follow_request.status = FollowRequest.Status.ACCEPTED
    follow_request.save()
    Follow.objects.get_or_create(
        follower=follow_request.requester, following=actor_pen_name
    )
    return render_htmx_or_redirect(
        request,
        "social/_request_row.html",
        {"req": follow_request, "label": "Accepted"},
        fallback="social:follow_requests",
    )


@login_required
@require_POST
@with_selected_pen_name
def decline_request(request, actor_pen_name, request_id):
    follow_request = get_object_or_404(
        FollowRequest,
        pk=request_id,
        target=actor_pen_name,
        status=FollowRequest.Status.PENDING,
    )
    follow_request.status = FollowRequest.Status.DECLINED
    follow_request.declined_at = timezone.now()
    follow_request.save()
    return render_htmx_or_redirect(
        request,
        "social/_request_row.html",
        {"req": follow_request, "label": "Declined"},
        fallback="social:follow_requests",
    )


@login_required
@require_POST
@with_selected_pen_name
def disallow_request(request, actor_pen_name, request_id):
    # DISALLOWED prevents further follow requests; public posts remain visible (distinct from Block which hides posts).
    # TODO: implement separate management UI user settings to manage DISALLOWED pen names.
    follow_request = get_object_or_404(
        FollowRequest, pk=request_id, target=actor_pen_name
    )
    follow_request.status = FollowRequest.Status.DISALLOWED
    follow_request.save()
    return render_htmx_or_redirect(
        request,
        "social/_request_row.html",
        {"req": follow_request, "label": "Disallowed"},
        fallback="social:follow_requests",
    )


@login_required
@require_POST
@with_selected_pen_name
def block_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot block self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot block own pen_name")
    if has_block_between(actor_pen_name, target):
        return render_htmx_or_redirect(
            request,
            "social/_block_button.html",
            {"pen_name": target, "is_blocked": True},
            fallback=target.get_absolute_url(),
        )
    Block.objects.get_or_create(blocker=actor_pen_name, blocked=target)
    Follow.objects.filter(
        Q(follower=actor_pen_name, following=target)
        | Q(follower=target, following=actor_pen_name)
    ).delete()
    FollowRequest.objects.filter(
        Q(requester=actor_pen_name, target=target)
        | Q(requester=target, target=actor_pen_name)
    ).delete()
    return render_htmx_or_redirect(
        request,
        "social/_block_button.html",
        {"pen_name": target, "is_blocked": True},
        fallback=target.get_absolute_url(),
    )


@login_required
@require_POST
@with_selected_pen_name
def unblock_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    Block.objects.filter(blocker=actor_pen_name, blocked=target).delete()
    return render_htmx_or_redirect(
        request,
        "social/_block_button.html",
        {"pen_name": target, "is_blocked": False},
        fallback=target.get_absolute_url(),
    )


@login_required
@require_POST
@with_selected_pen_name
def mute_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot mute self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        raise PermissionDenied("Cannot mute own pen_name")
    if has_block_between(actor_pen_name, target):
        raise Http404("Not available")
    Mute.objects.get_or_create(muter=actor_pen_name, muted=target)
    return render_htmx_or_redirect(
        request,
        "social/_mute_button.html",
        {"pen_name": target, "is_muted": True},
        fallback=target.get_absolute_url(),
    )


@login_required
@require_POST
@with_selected_pen_name
def unmute_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    Mute.objects.filter(muter=actor_pen_name, muted=target).delete()
    return render_htmx_or_redirect(
        request,
        "social/_mute_button.html",
        {"pen_name": target, "is_muted": False},
        fallback=target.get_absolute_url(),
    )


class FollowRequestListView(SelectedPenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/follow_requests.html"
    context_object_name = "requests"

    def get_queryset(self):
        return FollowRequest.objects.filter(
            target=self.actor_pen_name,
            status=FollowRequest.Status.PENDING,
            expires_at__gt=timezone.now(),
        ).select_related("requester")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


class BlockListView(SelectedPenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/block_list.html"
    context_object_name = "blocks"

    def get_queryset(self):
        return Block.objects.filter(blocker=self.actor_pen_name).select_related(
            "blocked"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


class MuteListView(SelectedPenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/mute_list.html"
    context_object_name = "mutes"

    def get_queryset(self):
        return Mute.objects.filter(muter=self.actor_pen_name).select_related("muted")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


@login_required
@with_selected_pen_name
def settings_view(request, pen_name):
    pending_count = FollowRequest.objects.filter(
        target=pen_name,
        status=FollowRequest.Status.PENDING,
        expires_at__gt=timezone.now(),
    ).count()
    blocks = Block.objects.filter(blocker=pen_name).select_related("blocked")
    mutes = Mute.objects.filter(muter=pen_name).select_related("muted")
    return render(
        request,
        "social/settings.html",
        {
            "pen_name": pen_name,
            "pending_count": pending_count,
            "block_count": blocks.count(),
            "mute_count": mutes.count(),
            "blocks": blocks,
            "mutes": mutes,
        },
    )


class NotificationsView(SelectedPenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/notifications.html"
    context_object_name = "requests"

    def get_queryset(self):
        return (
            FollowRequest.objects.filter(
                target=self.actor_pen_name,
                status=FollowRequest.Status.PENDING,
                expires_at__gt=timezone.now(),
            )
            .select_related("requester")
            .order_by("-created_at")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        context["pending_count"] = context["requests"].count()
        return context


# Explicit subscribe/unsubscribe to prevent race conditions on fast double-clicks.
@login_required
@require_POST
@with_selected_pen_name
def subscribe_tag(request, actor_pen_name, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.get_or_create(pen_name=actor_pen_name, tag=tag_obj)
    return render_htmx_or_redirect(
        request,
        "social/_tag_subscribe_button.html",
        {"tag": tag_obj, "is_subscribed": True},
        fallback=f"/tags/{tag_obj.name}/",
    )


@login_required
@require_POST
@with_selected_pen_name
def unsubscribe_tag(request, actor_pen_name, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.filter(pen_name=actor_pen_name, tag=tag_obj).delete()
    return render_htmx_or_redirect(
        request,
        "social/_tag_subscribe_button.html",
        {"tag": tag_obj, "is_subscribed": False},
        fallback=f"/tags/{tag_obj.name}/",
    )
