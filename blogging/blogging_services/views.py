from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView
from social.models import (
    ExcludeMode,
    Follow,
    FollowRequest,
    Mute,
    Tag,
    TopicSubscription,
)
from social.models import (
    blocked_ids_for_pen as _blocked_ids_for_pen,
)
from social.models import (
    has_block_between as _has_block_between,
)
from social.models import (
    muted_ids_for_pen as _muted_ids_for_pen,
)
from users.models import PenName, UserProfile

from .forms import PostForm
from .models import Post


def _exclude_blocked_muted(
    queryset, actor, field="pen_name_id__in", mode: ExcludeMode = ExcludeMode.BOTH
):
    if not actor:
        return queryset
    excluded_pen_ids = set()
    if mode in (ExcludeMode.BOTH, ExcludeMode.BLOCKED):
        excluded_pen_ids |= _blocked_ids_for_pen(actor)
    if mode in (ExcludeMode.BOTH, ExcludeMode.MUTED):
        excluded_pen_ids |= _muted_ids_for_pen(actor)
    return queryset.exclude(**{field: excluded_pen_ids})


def _get_active_actor(user):
    if not user or not getattr(user, "is_authenticated", False):
        return None
    profile = UserProfile.objects.filter(user=user).first()
    if not profile or not profile.selected_pen_name_id:
        return None
    return PenName.objects.filter(
        pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    ).first()


def _follow_context(user, target_pen):
    profile = get_object_or_404(UserProfile, user=user)
    selected = get_object_or_404(
        PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    )
    if (
        str(target_pen.pk) in (profile.pen_name_ids or [])
        or selected.pk == target_pen.pk
    ):
        return {"is_self": True}
    is_blocked = _has_block_between(selected, target_pen)
    is_muted = Mute.objects.filter(muter=selected, muted=target_pen).exists()
    return {
        "is_self": False,
        "is_blocked": is_blocked,
        "is_muted": is_muted,
        "is_following": Follow.objects.filter(
            follower=selected, following=target_pen
        ).exists(),
        "is_pending": FollowRequest.objects.filter(
            requester=selected, target=target_pen, status=FollowRequest.Status.PENDING
        ).exists(),
    }


def _trending_tags(limit=20, user=None):
    visibility_values = [Post.Visibility.PUBLIC]
    if user and user.is_authenticated:
        visibility_values.append(Post.Visibility.LOGGED_IN)
    tags_queryset = Tag.objects.filter(
        posttag__post__visibility__in=visibility_values,
        posttag__post__published_at__lte=timezone.now(),
        posttag__post__pen_name__status=PenName.Status.ACTIVE,
    )
    tags_queryset = _exclude_blocked_muted(
        tags_queryset,
        _get_active_actor(user),
        field="posttag__post__pen_name_id__in",
        mode=ExcludeMode.BOTH,
    )
    return tags_queryset.annotate(post_count=Count("posttag", distinct=True)).order_by(
        "-post_count"
    )[:limit]


def _visible_posts(user):
    base = (
        Post.objects.select_related("pen_name")
        .prefetch_related("tags")
        .filter(
            published_at__lte=timezone.now(),
            pen_name__status=PenName.Status.ACTIVE,
        )
    )
    if not user or not user.is_authenticated:
        return base.filter(visibility=Post.Visibility.PUBLIC)
    queryset = base.filter(
        visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
    )
    return _exclude_blocked_muted(queryset, _get_active_actor(user))


@login_required
def index(request):
    profile = get_object_or_404(UserProfile, user=request.user)
    selected_pen = get_object_or_404(
        PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    )
    following_ids = list(
        Follow.objects.filter(follower=selected_pen).values_list(
            "following_id", flat=True
        )
    )
    tag_ids = list(
        TopicSubscription.objects.filter(pen_name=selected_pen).values_list(
            "tag_id", flat=True
        )
    )
    mode = request.GET.get("mode", "both")

    queries = []
    if mode in ("following", "both") and following_ids:
        queries.append(Q(pen_name_id__in=following_ids))
    if mode in ("topics", "both") and tag_ids:
        queries.append(Q(tags__in=tag_ids))

    if not queries:
        posts = Post.objects.none()
    else:
        feed_query = queries[0]
        for query in queries[1:]:
            feed_query |= query
        posts = (
            Post.objects.select_related("pen_name")
            .prefetch_related("tags")
            .filter(
                feed_query,
                published_at__lte=timezone.now(),
                pen_name__status=PenName.Status.ACTIVE,
                visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN],
            )
            .distinct()
            .order_by("-published_at", "-created_at")
        )
        posts = _exclude_blocked_muted(posts, selected_pen)

    return render(
        request,
        "blogging_services/index.html",
        {
            "posts": posts,
            "selected_pen": selected_pen,
            "mode": mode,
            "subscribed_tag_ids": set(tag_ids),
            "trending_tags": _trending_tags(user=request.user),
        },
    )


@login_required
def create_post(request):
    profile = UserProfile.objects.get(user=request.user)
    selected_pen = get_object_or_404(
        PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    )
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            form.instance.pen_name = selected_pen
            if (
                not form.cleaned_data.get("published_at")
                and form.cleaned_data.get("visibility") == Post.Visibility.PUBLIC
            ):
                form.instance.published_at = timezone.now()
            post = form.save()
            return redirect("discover")
    else:
        form = PostForm()
    return render(request, "blogging_services/posts/post_form.html", {"form": form})


class TrendingTagsMixin:
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["trending_tags"] = _trending_tags(user=self.request.user)
        return context


class TagFeedView(TrendingTagsMixin, ListView):
    template_name = "blogging_services/tag_feed.html"

    def get_queryset(self):
        self.tag = get_object_or_404(Tag, name=self.kwargs["tag"])
        return _visible_posts(self.request.user).filter(tags=self.tag)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["tag"] = self.tag
        context["is_subscribed"] = False
        if not self.request.user.is_authenticated:
            return context
        profile = get_object_or_404(UserProfile, user=self.request.user)
        selected_pen = get_object_or_404(
            PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
        )
        context["selected_pen"] = selected_pen
        context["is_subscribed"] = TopicSubscription.objects.filter(
            pen_name=selected_pen, tag=self.tag
        ).exists()
        return context


class TagListView(TrendingTagsMixin, ListView):
    template_name = "blogging_services/tag_list.html"
    context_object_name = "tags"

    def get_queryset(self):
        return _trending_tags(limit=100, user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["subscribed_tag_ids"] = set()
        if not self.request.user.is_authenticated:
            return context
        profile = get_object_or_404(UserProfile, user=self.request.user)
        selected_pen = get_object_or_404(
            PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
        )
        context["subscribed_tag_ids"] = set(
            TopicSubscription.objects.filter(pen_name=selected_pen).values_list(
                "tag_id", flat=True
            )
        )
        return context


class PostListView(TrendingTagsMixin, ListView):
    template_name = "blogging_services/posts/discover.html"

    def get_queryset(self):
        return _visible_posts(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_public_feed"] = not self.request.user.is_authenticated
        if self.request.user.is_authenticated:
            profile = UserProfile.objects.get(user=self.request.user)
            selected_pen = PenName.objects.get(
                pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
            )
            following_ids = set(
                Follow.objects.filter(follower=selected_pen).values_list(
                    "following_id", flat=True
                )
            )
            pending_ids = set(
                FollowRequest.objects.filter(
                    requester=selected_pen, status=FollowRequest.Status.PENDING
                ).values_list("target_id", flat=True)
            )
            vault_ids = set(profile.pen_name_ids or [])
            context["following_ids"] = following_ids
            context["pending_ids"] = pending_ids
            context["selected_pen_id"] = selected_pen.pk
            context["vault_ids"] = vault_ids
            context["subscribed_tag_ids"] = set(
                TopicSubscription.objects.filter(pen_name=selected_pen).values_list(
                    "tag_id", flat=True
                )
            )
            context["blocked_ids"] = _blocked_ids_for_pen(selected_pen)
            context["muted_ids"] = _muted_ids_for_pen(selected_pen)
        return context


class PostDetailView(DetailView):
    template_name = "blogging_services/posts/post_detail.html"
    slug_field = "slug"
    slug_url_kwarg = "slug"

    def get_queryset(self):
        query_set = Post.objects.select_related("pen_name").filter(
            pen_name__status=PenName.Status.ACTIVE,
        )
        return query_set

    def get_object(self, queryset=None):
        if queryset is None:
            queryset = self.get_queryset()
        post_obj = get_object_or_404(
            queryset,
            slug=self.kwargs.get(self.slug_url_kwarg),
            pen_name__nickname=self.kwargs.get("pen_slug"),
        )
        is_private = post_obj.visibility == Post.Visibility.PRIVATE
        is_logged_in_only = (
            post_obj.visibility == Post.Visibility.LOGGED_IN
            and not self.request.user.is_authenticated
        )
        is_not_published = (
            post_obj.published_at is None or post_obj.published_at > timezone.now()
        )
        if is_private or is_logged_in_only or is_not_published:
            raise Http404()
        actor_pen = _get_active_actor(self.request.user)
        if actor_pen and _has_block_between(actor_pen, post_obj.pen_name):
            raise Http404("Not available")
        return post_obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.is_authenticated:
            context.update(_follow_context(self.request.user, self.object.pen_name))
        return context


class PenNameProfileView(DetailView):
    model = PenName
    slug_field = "nickname"
    slug_url_kwarg = "pen_slug"
    template_name = "blogging_services/pen_profile.html"

    def get_object(self, queryset=None):
        target_pen = get_object_or_404(
            PenName, nickname=self.kwargs.get("pen_slug"), status=PenName.Status.ACTIVE
        )
        actor_pen = _get_active_actor(self.request.user)
        if actor_pen and _has_block_between(actor_pen, target_pen):
            raise Http404("Not available")
        return target_pen

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        target_pen = self.object
        base_posts = Post.objects.select_related("pen_name").filter(
            pen_name=target_pen,
            pen_name__status=PenName.Status.ACTIVE,
            published_at__lte=timezone.now(),
        )
        if self.request.user.is_authenticated:
            visibility_filter = [Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
        else:
            visibility_filter = [Post.Visibility.PUBLIC]
        context["posts"] = base_posts.filter(visibility__in=visibility_filter)
        if self.request.user.is_authenticated:
            context.update(_follow_context(self.request.user, target_pen))
        return context
