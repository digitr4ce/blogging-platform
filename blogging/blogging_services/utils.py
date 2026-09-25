from blogging_platform.utils import get_active_pen_name
from django.db.models import Count
from django.utils import timezone
from social.models import (
    ExcludeMode,
    Follow,
    FollowRequest,
    Mute,
    Tag,
    blocked_ids_for_pen_name,
    can_message,
    has_block_between,
    muted_ids_for_pen_name,
)
from users.models import PenName, UserProfile

from blogging_services.models import Post


def exclude_blocked_muted(queryset, actor, field="pen_name_id__in", mode=None):
    if not actor:
        return queryset
    if mode is None:
        mode = ExcludeMode.BOTH
    excluded_pen_ids = set()
    if mode in (ExcludeMode.BOTH, ExcludeMode.BLOCKED):
        excluded_pen_ids |= blocked_ids_for_pen_name(actor)
    if mode in (ExcludeMode.BOTH, ExcludeMode.MUTED):
        excluded_pen_ids |= muted_ids_for_pen_name(actor)
    return queryset.exclude(**{field: excluded_pen_ids})


def get_follow_context(user, target_pen_name):
    selected = get_active_pen_name(user)
    if not selected:
        return {
            "is_self": False,
            "is_blocked": False,
            "is_muted": False,
            "is_following": False,
            "is_pending": False,
            "can_message": False,
        }
    profile = UserProfile.objects.get(user=user)
    if (
        str(target_pen_name.pk) in (profile.pen_name_ids or [])
        or selected.pk == target_pen_name.pk
    ):
        return {"is_self": True}
    is_blocked = has_block_between(selected, target_pen_name)
    is_muted = Mute.objects.filter(muter=selected, muted=target_pen_name).exists()
    return {
        "is_self": False,
        "is_blocked": is_blocked,
        "is_muted": is_muted,
        "is_following": Follow.objects.filter(
            follower=selected, following=target_pen_name
        ).exists(),
        "is_pending": FollowRequest.objects.filter(
            requester=selected,
            target=target_pen_name,
            status=FollowRequest.Status.PENDING,
        ).exists(),
        "can_message": can_message(selected, target_pen_name),
    }


def get_trending_tags(limit=20, user=None):
    visibility_values = [Post.Visibility.PUBLIC]
    if user and user.is_authenticated:
        visibility_values.append(Post.Visibility.LOGGED_IN)
    tags_queryset = Tag.objects.filter(
        posttag__post__visibility__in=visibility_values,
        posttag__post__published_at__lte=timezone.now(),
        posttag__post__pen_name__status=PenName.Status.ACTIVE,
    )
    tags_queryset = exclude_blocked_muted(
        tags_queryset,
        get_active_pen_name(user),
        field="posttag__post__pen_name_id__in",
        mode=ExcludeMode.BOTH,
    )
    return tags_queryset.annotate(post_count=Count("posttag", distinct=True)).order_by(
        "-post_count"
    )[:limit]


def get_visible_posts(user):
    base = (
        Post.objects.select_related("pen_name")
        .prefetch_related("tags")
        .filter(
            published_at__lte=timezone.now(),
            pen_name__status=PenName.Status.ACTIVE,
        )
        .exclude(visibility=Post.Visibility.PENDING_REVIEW)
    )
    if not user or not user.is_authenticated:
        return base.filter(visibility=Post.Visibility.PUBLIC)
    queryset = base.filter(
        visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
    )
    return exclude_blocked_muted(queryset, get_active_pen_name(user))
