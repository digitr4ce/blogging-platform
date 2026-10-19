from datetime import timedelta

from blogging_platform.utils import (
    RequirePenNameMixin,
    render_htmx_or_redirect,
    require_pen_name,
    safe_redirect,
)
from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Count, F, OuterRef, Prefetch, Q, Subquery
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.decorators.http import require_POST
from django.views.generic import ListView
from django_ratelimit.decorators import ratelimit
from users.models import PenName, UserProfile

from blogging_services.selectors import get_viewable_post_or_404
from blogging_services.utils import get_follow_context
from moderation.services import screen_comment

from .comment_service import (
    build_comment_section_context,
    create_comment,
    get_comment_page_number,
    soft_delete_comment,
    user_owns_comment,
)
from .forms import (
    CommentForm,
    ConversationStartForm,
    MessageForm,
    PenNamePrivacyForm,
    PenNameProfileForm,
)
from .models import (
    Block,
    Comment,
    Conversation,
    ConversationParticipant,
    Follow,
    FollowRequest,
    Message,
    Mute,
    Tag,
    TopicSubscription,
    can_message,
    has_block_between,
)


@login_required
@require_POST
@ratelimit(key="user", rate="30/h", method="POST", block=True)
@ratelimit(key="user", rate="100/d", method="POST", block=True)
@require_pen_name
def follow_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )

    if has_block_between(actor_pen_name, target):
        raise Http404("Not available")

    if FollowRequest.objects.filter(
        requester=actor_pen_name,
        target=target,
        status=FollowRequest.Status.DISALLOWED,
    ).exists():
        raise PermissionDenied("Follow requests disallowed")

    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot follow self")

    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        # "Not available" to preserve pseudonymous decoupling.
        raise Http404("Not available")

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
@require_pen_name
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
@require_pen_name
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
@require_pen_name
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
@require_pen_name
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
@require_pen_name
def block_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot block self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        # "Not available" to preserve pseudonymous decoupling.
        raise Http404("Not available")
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
@require_pen_name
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
@require_pen_name
def mute_pen_name(request, actor_pen_name, pen_name_slug):
    target = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    if actor_pen_name.pk == target.pk:
        raise PermissionDenied("Cannot mute self")
    profile = UserProfile.objects.get(user=request.user)
    if str(target.pk) in (profile.pen_name_ids or []):
        # "Not available" to preserve pseudonymous decoupling.
        raise Http404("Not available")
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
@require_pen_name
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


class FollowRequestListView(RequirePenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/follow_requests.html"
    context_object_name = "requests"

    def get_queryset(self):
        return FollowRequest.objects.pending_for(self.selected_pen_name).select_related(
            "requester"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


class BlockListView(RequirePenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/block_list.html"
    context_object_name = "blocks"

    def get_queryset(self):
        return Block.objects.filter(blocker=self.selected_pen_name).select_related(
            "blocked"
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


class MuteListView(RequirePenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/mute_list.html"
    context_object_name = "mutes"

    def get_queryset(self):
        return Mute.objects.filter(muter=self.selected_pen_name).select_related("muted")

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        return context


@login_required
@require_pen_name
def settings_view(request, pen_name):
    if request.method != "POST":
        form = PenNamePrivacyForm(instance=pen_name)
        return render(
            request,
            "social/settings.html",
            {"pen_name": pen_name, "form": form},
        )

    form = PenNamePrivacyForm(request.POST, instance=pen_name)
    if not form.is_valid():
        return render(
            request,
            "social/settings.html",
            {"pen_name": pen_name, "form": form},
        )

    previous_follow_privacy = pen_name.follow_privacy
    new_follow_privacy = form.cleaned_data["follow_privacy"]
    form.save()
    if (
        previous_follow_privacy == PenName.FollowPrivacy.PRIVATE
        and new_follow_privacy == PenName.FollowPrivacy.PUBLIC
    ):
        pending_follow_requests_queryset = FollowRequest.objects.filter(
            target=pen_name, status=FollowRequest.Status.PENDING
        ).select_related("requester")
        pending_follow_requests_list = list(pending_follow_requests_queryset)
        if pending_follow_requests_list:
            with transaction.atomic():
                follows_to_create = []
                for follow_request in pending_follow_requests_list:
                    follows_to_create.append(
                        Follow(
                            follower=follow_request.requester,
                            following=pen_name,
                        )
                    )
                Follow.objects.bulk_create(follows_to_create, ignore_conflicts=True)
                follow_request_ids = []
                for follow_request in pending_follow_requests_list:
                    follow_request_ids.append(follow_request.pk)
                FollowRequest.objects.filter(pk__in=follow_request_ids).update(
                    status=FollowRequest.Status.ACCEPTED
                )

    return render(
        request,
        "social/settings.html",
        {"pen_name": pen_name, "form": form, "saved": True},
    )


@login_required
@require_pen_name
def profile_settings_view(request, pen_name):
    if request.method == "POST":
        form = PenNameProfileForm(request.POST, instance=pen_name)
        if form.is_valid():
            form.save()
            return render(
                request,
                "social/profile_settings.html",
                {"pen_name": pen_name, "form": form, "saved": True},
            )
    else:
        form = PenNameProfileForm(instance=pen_name)

    return render(
        request,
        "social/profile_settings.html",
        {"pen_name": pen_name, "form": form},
    )


class NotificationsView(RequirePenNameMixin, LoginRequiredMixin, ListView):
    template_name = "social/notifications.html"
    context_object_name = "requests"

    def get_queryset(self):
        return (
            FollowRequest.objects.pending_for(self.selected_pen_name)
            .select_related("requester")
            .order_by("-created_at")
        )

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["pen_name"] = self.selected_pen_name
        context["pending_count"] = context["requests"].count()

        conversation_ids = list(
            ConversationParticipant.objects.filter(
                pen_name=self.selected_pen_name
            ).values_list("conversation_id", flat=True)
        )
        if conversation_ids:
            unread_messages_queryset = (
                Message.objects.filter(conversation_id__in=conversation_ids)
                .exclude(sender=self.selected_pen_name)
                .filter(
                    Q(
                        conversation__participants__pen_name=self.selected_pen_name,
                        conversation__participants__last_read_at__isnull=True,
                    )
                    | Q(
                        conversation__participants__pen_name=self.selected_pen_name,
                        conversation__participants__last_read_at__lt=F("created_at"),
                    )
                )
                .select_related("sender", "conversation")
                .order_by("-created_at")
                .distinct()
            )
        else:
            unread_messages_queryset = Message.objects.none()

        paginator = Paginator(unread_messages_queryset, 10)
        message_page_number = self.request.GET.get("message_page")
        message_page_obj = paginator.get_page(message_page_number)
        context["message_notifications"] = message_page_obj.object_list
        context["message_count"] = paginator.count
        context["message_page_obj"] = message_page_obj
        return context


@login_required
@require_pen_name
def inbox_list(request, actor_pen_name):
    last_read_subquery = ConversationParticipant.objects.filter(
        conversation=OuterRef("pk"), pen_name=actor_pen_name
    ).values("last_read_at")[:1]

    conversations = (
        Conversation.objects.filter(participants__pen_name=actor_pen_name)
        .annotate(user_last_read_at=Subquery(last_read_subquery))
        .annotate(
            unread_count=Count(
                "messages",
                filter=~Q(messages__sender=actor_pen_name)
                & (
                    Q(user_last_read_at__isnull=True)
                    | Q(messages__created_at__gt=F("user_last_read_at"))
                ),
                distinct=True,
            )
        )
        .order_by("-updated_at")
        .prefetch_related(
            "participants__pen_name",
            Prefetch(
                "messages",
                queryset=Message.objects.select_related("sender").order_by(
                    "-created_at"
                ),
                to_attr="prefetched_last_messages",
            ),
        )
    )

    conversation_data = []
    for conversation in conversations:
        other_pen_names = []
        for participant in conversation.participants.all():
            if participant.pen_name_id != actor_pen_name.pk:
                other_pen_names.append(participant.pen_name)

        if conversation.prefetched_last_messages:
            last_message = conversation.prefetched_last_messages[0]
        else:
            last_message = None

        conversation_data.append(
            {
                "conversation": conversation,
                "others": other_pen_names,
                "unread": conversation.unread_count,
                "last_message": last_message,
            }
        )

    return render(
        request,
        "social/inbox_list.html",
        {"pen_name": actor_pen_name, "conversations": conversation_data},
    )


def _get_conversation_or_404(conv_id, actor_pen_name):
    try:
        return Conversation.objects.get(
            pk=conv_id, participants__pen_name=actor_pen_name
        )
    except Conversation.DoesNotExist:
        if Conversation.objects.filter(pk=conv_id).exists():
            raise PermissionDenied("Not a participant")
        raise Http404("Conversation not found")


def _get_conversation_detail_data(conversation, actor_pen_name):
    messages = conversation.messages.select_related("sender", "parent").order_by(
        "created_at"
    )
    participants = conversation.participants.select_related("pen_name")
    other_pen_names = []
    for participant in participants:
        if participant.pen_name_id != actor_pen_name.pk:
            other_pen_names.append(participant.pen_name)
    return messages, participants, other_pen_names


@login_required
@require_pen_name
def inbox_detail(request, actor_pen_name, conv_id):
    conv = _get_conversation_or_404(conv_id, actor_pen_name)
    ConversationParticipant.objects.filter(
        conversation=conv, pen_name=actor_pen_name
    ).update(last_read_at=timezone.now())
    form = MessageForm()
    messages, participants, other_pen_names = _get_conversation_detail_data(
        conv, actor_pen_name
    )
    return render(
        request,
        "social/inbox_detail.html",
        {
            "pen_name": actor_pen_name,
            "conversation": conv,
            "messages": messages,
            "participants": participants,
            "others": other_pen_names,
            "form": form,
        },
    )


@login_required
@require_POST
@ratelimit(key="user", rate="10/h", method="POST", block=True)
@ratelimit(key="user", rate="50/d", method="POST", block=True)
@require_pen_name
def reply_message(request, actor_pen_name, conv_id):
    conv = _get_conversation_or_404(conv_id, actor_pen_name)
    form = MessageForm(request.POST)
    if not form.is_valid():
        messages, participants, other_pen_names = _get_conversation_detail_data(
            conv, actor_pen_name
        )
        return render(
            request,
            "social/inbox_detail.html",
            {
                "pen_name": actor_pen_name,
                "conversation": conv,
                "messages": messages,
                "participants": participants,
                "others": other_pen_names,
                "form": form,
            },
        )
    participants = conv.participants.select_related("pen_name")
    for part in participants:
        other = part.pen_name
        if other.pk == actor_pen_name.pk:
            continue
        if has_block_between(actor_pen_name, other):
            raise Http404("Not available")
    parent = None
    parent_id = form.cleaned_data.get("parent")
    if parent_id:
        parent = get_object_or_404(Message, pk=parent_id, conversation=conv)
    body = form.cleaned_data["body"]
    Message.objects.create(
        conversation=conv, sender=actor_pen_name, parent=parent, body=body
    )
    conv.save(update_fields=["updated_at"])
    ConversationParticipant.objects.filter(
        conversation=conv, pen_name=actor_pen_name
    ).update(last_read_at=timezone.now())
    return safe_redirect(request, fallback=f"/social/inbox/{conv.pk}/")


@login_required
@ratelimit(key="user", rate="10/h", method="POST", block=True)
@ratelimit(key="user", rate="50/d", method="POST", block=True)
@require_pen_name
def start_conversation(request, actor_pen_name, pen_name_slug):
    recipient = get_object_or_404(
        PenName, nickname=pen_name_slug, status=PenName.Status.ACTIVE
    )
    if actor_pen_name.pk == recipient.pk:
        raise PermissionDenied("Cannot message self")
    profile = UserProfile.objects.get(user=request.user)
    if str(recipient.pk) in (profile.pen_name_ids or []):
        # "Not available" to preserve pseudonymous decoupling.
        raise Http404("Not available")
    if not can_message(actor_pen_name, recipient):
        raise PermissionDenied("Cannot message this pen name")
    if request.method == "POST":
        form = ConversationStartForm(request.POST)
        if form.is_valid():
            subject = form.cleaned_data.get("subject", "")
            body = form.cleaned_data["body"]
            conv = Conversation.objects.create(subject=subject)
            ConversationParticipant.objects.create(
                conversation=conv, pen_name=actor_pen_name
            )
            ConversationParticipant.objects.create(
                conversation=conv, pen_name=recipient
            )
            Message.objects.create(conversation=conv, sender=actor_pen_name, body=body)
            conv.save(update_fields=["updated_at"])
            ConversationParticipant.objects.filter(
                conversation=conv, pen_name=actor_pen_name
            ).update(last_read_at=timezone.now())
            return safe_redirect(request, fallback=f"/social/inbox/{conv.pk}/")
    else:
        form = ConversationStartForm()
    return render(
        request,
        "social/inbox_start.html",
        {"pen_name": actor_pen_name, "recipient": recipient, "form": form},
    )


# Explicit subscribe/unsubscribe to prevent race conditions on fast double-clicks.
@login_required
@require_POST
@require_pen_name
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
@require_pen_name
def unsubscribe_tag(request, actor_pen_name, tag):
    tag_obj = get_object_or_404(Tag, name=tag)
    TopicSubscription.objects.filter(pen_name=actor_pen_name, tag=tag_obj).delete()
    return render_htmx_or_redirect(
        request,
        "social/_tag_subscribe_button.html",
        {"tag": tag_obj, "is_subscribed": False},
        fallback=f"/tags/{tag_obj.name}/",
    )


@login_required
@require_POST
@ratelimit(key="user", rate="1/s", method="POST", block=True)
@ratelimit(key="user", rate="20/m", method="POST", block=True)
@ratelimit(key="user", rate="100/h", method="POST", block=True)
@require_pen_name
def comment_create(request, _actor_pen_name, post_id):
    post_obj = get_viewable_post_or_404(request.user, pk=post_id, record_view=False)
    form = CommentForm(request.POST, user=request.user)
    if form.is_valid():
        try:
            comment = create_comment(post_obj, request.user, form)
        except ValidationError as error:
            form.add_error(None, error)
        else:
            if screen_comment(comment):
                messages.info(
                    request,
                    "Your comment is held for review because it matched automated screening.",
                )
            page_number = get_comment_page_number(comment, request.user)
            return redirect(
                f"{comment.post.get_absolute_url()}"
                f"?comment_page={page_number}#comment-{comment.pk}"
            )
    context = build_comment_section_context(request, post_obj, bound_form=form)
    context["object"] = post_obj
    context.update(get_follow_context(request.user, post_obj.pen_name))
    return render(request, "blogging_services/posts/post_detail.html", context)


@login_required
@require_POST
def comment_delete(request, comment_id):
    comment = get_object_or_404(
        Comment.objects.select_related("post"),
        pk=comment_id,
    )
    if not user_owns_comment(comment, request.user):
        raise PermissionDenied("You can only delete your own comments.")
    soft_delete_comment(comment)
    return redirect(f"{comment.post.get_absolute_url()}#comments")
