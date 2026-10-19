from django.core.cache import cache
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.utils import timezone
from blogging_platform.utils import get_active_pen_name
from social.models import has_block_between
from users.models import PenName

from .models import Post


def get_viewable_post_or_404(
    user,
    *,
    pk=None,
    pen_name_slug=None,
    slug=None,
    record_view=True,
):
    queryset = Post.objects.select_related("pen_name").filter(
        pen_name__status=PenName.Status.ACTIVE,
    )
    if pk is not None:
        post_obj = get_object_or_404(queryset, pk=pk)
    else:
        post_obj = get_object_or_404(
            queryset,
            slug=slug,
            pen_name__nickname=pen_name_slug,
        )
    if post_obj.visibility == Post.Visibility.PENDING_REVIEW:
        raise Http404()
    is_private = post_obj.visibility == Post.Visibility.PRIVATE
    is_logged_in_only = (
        post_obj.visibility == Post.Visibility.LOGGED_IN and not user.is_authenticated
    )
    is_not_published = (
        post_obj.published_at is None or post_obj.published_at > timezone.now()
    )
    if is_private or is_logged_in_only or is_not_published:
        raise Http404()
    actor_pen_name = get_active_pen_name(user)
    if actor_pen_name and has_block_between(actor_pen_name, post_obj.pen_name):
        raise Http404("Not available")
    if actor_pen_name and record_view:
        cache.set(
            f"view:start:{actor_pen_name.pk}:{post_obj.pk}",
            timezone.now().timestamp(),
            3600,
        )
    return post_obj
