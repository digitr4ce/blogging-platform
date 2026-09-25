from blogging_platform.utils import (
    PenRequiredMixin,
    get_active_pen_name,
    pen_required,
    safe_redirect,
)
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db.models import Q
from django.http import Http404
from django.shortcuts import get_object_or_404, render
from django.utils import timezone
from django.views.generic import DetailView, ListView
from django_ratelimit.decorators import ratelimit
from social.models import (
    Follow,
    FollowRequest,
    Tag,
    TopicSubscription,
    blocked_ids_for_pen_name,
    has_block_between,
    muted_ids_for_pen_name,
)
from users.models import PenName, UserProfile

from moderation.models import Report
from moderation.services import should_auto_queue

from .forms import PostForm
from .models import Post
from .utils import (
    exclude_blocked_muted,
    get_follow_context,
    get_trending_tags,
    get_visible_posts,
)


@login_required
@pen_required
def index(request):
    selected_pen_name = get_active_pen_name(request.user)
    following_ids = list(
        Follow.objects.filter(follower=selected_pen_name).values_list(
            "following_id", flat=True
        )
    )
    tag_ids = list(
        TopicSubscription.objects.filter(pen_name=selected_pen_name).values_list(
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
            .exclude(visibility=Post.Visibility.PENDING_REVIEW)
            .distinct()
            .order_by("-published_at", "-created_at")
        )
        posts = exclude_blocked_muted(posts, selected_pen_name)

    return render(
        request,
        "blogging_services/index.html",
        {
            "posts": posts,
            "selected_pen_name": selected_pen_name,
            "mode": mode,
            "subscribed_tag_ids": set(tag_ids),
            "trending_tags": get_trending_tags(user=request.user),
        },
    )


@login_required
@pen_required
@ratelimit(key="user", rate="1/s", method="POST", block=True)
@ratelimit(key="user", rate="20/m", method="POST", block=True)
@ratelimit(key="user", rate="100/h", method="POST", block=True)
def create_post(request):
    selected_pen_name = get_active_pen_name(request.user)
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            form.instance.pen_name = selected_pen_name
            if (
                not form.cleaned_data.get("published_at")
                and form.cleaned_data.get("visibility") == Post.Visibility.PUBLIC
            ):
                form.instance.published_at = timezone.now()
            text = f"{form.cleaned_data.get('title', '')} {form.cleaned_data.get('description', '')} {form.cleaned_data.get('content', '')}"
            if should_auto_queue(text, selected_pen_name):
                form.instance.visibility = Post.Visibility.PENDING_REVIEW
            post = form.save()
            if post.visibility == Post.Visibility.PENDING_REVIEW:
                Report.objects.get_or_create(
                    reporter=selected_pen_name,
                    target_type=Report.TargetType.POST,
                    target_id=str(post.id),
                    status=Report.Status.PENDING,
                    auto_flagged=True,
                    defaults={
                        "target_url": post.get_absolute_url(),
                        "target_snapshot": (text[:2000]),
                        "reason": "auto_flagged: word-list triggered",
                    },
                )
            return safe_redirect(request, "discover")
    else:
        form = PostForm()
    return render(request, "blogging_services/posts/post_form.html", {"form": form})


class TrendingTagsMixin:
    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["trending_tags"] = get_trending_tags(user=self.request.user)
        return context


class TagFeedView(PenRequiredMixin, TrendingTagsMixin, ListView):
    template_name = "blogging_services/tag_feed.html"

    def get_queryset(self):
        self.tag = get_object_or_404(Tag, name=self.kwargs["tag"])
        return get_visible_posts(self.request.user).filter(tags=self.tag)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["tag"] = self.tag
        context["is_subscribed"] = False
        if not self.request.user.is_authenticated:
            return context
        selected_pen_name = get_active_pen_name(self.request.user)
        if not selected_pen_name:
            return context
        context["selected_pen_name"] = selected_pen_name
        context["is_subscribed"] = TopicSubscription.objects.filter(
            pen_name=selected_pen_name, tag=self.tag
        ).exists()
        return context


class TagListView(PenRequiredMixin, TrendingTagsMixin, ListView):
    template_name = "blogging_services/tag_list.html"
    context_object_name = "tags"

    def get_queryset(self):
        return get_trending_tags(limit=100, user=self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["subscribed_tag_ids"] = set()
        if not self.request.user.is_authenticated:
            return context
        selected_pen_name = get_active_pen_name(self.request.user)
        if not selected_pen_name:
            return context
        context["subscribed_tag_ids"] = set(
            TopicSubscription.objects.filter(pen_name=selected_pen_name).values_list(
                "tag_id", flat=True
            )
        )
        return context


class PostListView(PenRequiredMixin, TrendingTagsMixin, ListView):
    template_name = "blogging_services/posts/discover.html"

    def get_queryset(self):
        return get_visible_posts(self.request.user)

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        context["is_public_feed"] = not self.request.user.is_authenticated
        if self.request.user.is_authenticated:
            profile = UserProfile.objects.get(user=self.request.user)
            selected_pen_name = get_active_pen_name(self.request.user)
            if not selected_pen_name:
                return context
            following_ids = set(
                Follow.objects.filter(follower=selected_pen_name).values_list(
                    "following_id", flat=True
                )
            )
            pending_ids = set(
                FollowRequest.objects.filter(
                    requester=selected_pen_name, status=FollowRequest.Status.PENDING
                ).values_list("target_id", flat=True)
            )
            vault_ids = set(profile.pen_name_ids or [])
            context["following_ids"] = following_ids
            context["pending_ids"] = pending_ids
            context["selected_pen_id"] = selected_pen_name.pk
            context["vault_ids"] = vault_ids
            context["subscribed_tag_ids"] = set(
                TopicSubscription.objects.filter(
                    pen_name=selected_pen_name
                ).values_list("tag_id", flat=True)
            )
            context["blocked_ids"] = blocked_ids_for_pen_name(selected_pen_name)
            context["muted_ids"] = muted_ids_for_pen_name(selected_pen_name)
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
            pen_name__nickname=self.kwargs.get("pen_name_slug"),
        )
        # PENDING_REVIEW hidden from everyone on public URL — only via admin change page.
        if post_obj.visibility == Post.Visibility.PENDING_REVIEW:
            raise Http404()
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
        actor_pen_name = get_active_pen_name(self.request.user)
        if actor_pen_name and has_block_between(actor_pen_name, post_obj.pen_name):
            raise Http404("Not available")
        # record view start for noscript fallback
        if actor_pen_name:
            cache.set(
                f"view:start:{actor_pen_name.pk}:{post_obj.pk}",
                timezone.now().timestamp(),
                3600,
            )
        return post_obj

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        if self.request.user.is_authenticated:
            context.update(get_follow_context(self.request.user, self.object.pen_name))
        return context


class PenNameProfileView(DetailView):
    model = PenName
    slug_field = "nickname"
    slug_url_kwarg = "pen_name_slug"
    template_name = "blogging_services/pen_profile.html"

    def get_object(self, queryset=None):
        target_pen_name = get_object_or_404(
            PenName,
            nickname=self.kwargs.get("pen_name_slug"),
            status=PenName.Status.ACTIVE,
        )
        actor_pen_name = get_active_pen_name(self.request.user)
        if actor_pen_name and has_block_between(actor_pen_name, target_pen_name):
            raise Http404("Not available")
        return target_pen_name

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        target_pen_name = self.object
        base_posts = Post.objects.select_related("pen_name").filter(
            pen_name=target_pen_name,
            pen_name__status=PenName.Status.ACTIVE,
            published_at__lte=timezone.now(),
        )
        if self.request.user.is_authenticated:
            visibility_filter = [Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
        else:
            visibility_filter = [Post.Visibility.PUBLIC]
        context["posts"] = base_posts.filter(visibility__in=visibility_filter)
        if self.request.user.is_authenticated:
            context.update(get_follow_context(self.request.user, target_pen_name))
        return context
