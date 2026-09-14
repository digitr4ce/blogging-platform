from django.contrib.auth.decorators import login_required
from django.db.models import Count, Q
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView
from social.models import Follow, FollowRequest, Tag, TopicSubscription
from users.models import PenName, UserProfile

from .forms import PostForm
from .models import Post


def _follow_context(user, target_pen):
    profile = get_object_or_404(UserProfile, user=user)
    selected = get_object_or_404(PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE)
    if str(target_pen.pk) in (profile.pen_name_ids or []) or selected.pk == target_pen.pk:
        return {"is_self": True}
    return {
        "is_self": False,
        "is_following": Follow.objects.filter(follower=selected, following=target_pen).exists(),
        "is_pending": FollowRequest.objects.filter(
            requester=selected, target=target_pen, status=FollowRequest.Status.PENDING
        ).exists(),
    }


def _trending_tags(limit=20, user=None):
    vis = [Post.Visibility.PUBLIC]
    if user and user.is_authenticated:
        vis.append(Post.Visibility.LOGGED_IN)
    return (
        Tag.objects.filter(
            posttag__post__visibility__in=vis,
            posttag__post__published_at__lte=timezone.now(),
            posttag__post__pen_name__status=PenName.Status.ACTIVE,
        )
        .annotate(post_count=Count("posttag", distinct=True))
        .order_by("-post_count")[:limit]
    )


def _visible_posts(user):
    base = Post.objects.select_related("pen_name").prefetch_related("tags").filter(
        published_at__lte=timezone.now(),
        pen_name__status=PenName.Status.ACTIVE,
    )
    if user and user.is_authenticated:
        return base.filter(visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN])
    return base.filter(visibility=Post.Visibility.PUBLIC)


@login_required
def index(request):
    profile = get_object_or_404(UserProfile, user=request.user)
    selected_pen = get_object_or_404(PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE)
    following_ids = list(Follow.objects.filter(follower=selected_pen).values_list("following_id", flat=True))
    tag_ids = list(TopicSubscription.objects.filter(pen_name=selected_pen).values_list("tag_id", flat=True))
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
    selected_pen = get_object_or_404(PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE)
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            form.instance.pen_name = selected_pen
            if not form.cleaned_data.get("published_at") and form.cleaned_data.get("visibility") == Post.Visibility.PUBLIC:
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
            TopicSubscription.objects.filter(pen_name=selected_pen).values_list("tag_id", flat=True)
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
                Follow.objects.filter(follower=selected_pen).values_list("following_id", flat=True)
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
                TopicSubscription.objects.filter(pen_name=selected_pen).values_list("tag_id", flat=True)
            )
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
        obj = get_object_or_404(
            queryset,
            slug=self.kwargs.get(self.slug_url_kwarg),
            pen_name__nickname=self.kwargs.get("pen_slug"),
        )
        is_private = obj.visibility == Post.Visibility.PRIVATE
        is_logged_in_only = (
            obj.visibility == Post.Visibility.LOGGED_IN and not self.request.user.is_authenticated
        )
        is_not_published = obj.published_at is None or obj.published_at > timezone.now()
        if is_private or is_logged_in_only or is_not_published:
            raise Http404()
        return obj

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
        pen = get_object_or_404(PenName, nickname=self.kwargs.get("pen_slug"), status=PenName.Status.ACTIVE)
        return pen

    def get_context_data(self, **kwargs):
        context = super().get_context_data(**kwargs)
        pen = self.object
        base_posts = Post.objects.select_related("pen_name").filter(
            pen_name=pen,
            pen_name__status=PenName.Status.ACTIVE,
            published_at__lte=timezone.now(),
        )
        if self.request.user.is_authenticated:
            visibility_filter = [Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
        else:
            visibility_filter = [Post.Visibility.PUBLIC]
        context["posts"] = base_posts.filter(visibility__in=visibility_filter)
        if self.request.user.is_authenticated:
            context.update(_follow_context(self.request.user, pen))
        return context
