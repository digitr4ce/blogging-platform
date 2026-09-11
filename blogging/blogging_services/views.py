from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView
from social.models import Follow, FollowRequest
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


@login_required
def index(request):
    profile = get_object_or_404(UserProfile, user=request.user)
    selected_pen = get_object_or_404(PenName, pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE)
    following_ids = list(Follow.objects.filter(follower=selected_pen).values_list("following_id", flat=True))
    base_query_set = Post.objects.select_related("pen_name").filter(
        published_at__lte=timezone.now(),
        pen_name__status=PenName.Status.ACTIVE,
        visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN],
        pen_name_id__in=following_ids,
    )

    # TODO: exclude Block/Mute when models exist
    # TODO: union subscribed TopicSubscription tags when Tags exist (currently following-only)
    posts = base_query_set.order_by("-published_at", "-created_at")

    return render(request, "blogging_services/index.html", {"posts": posts, "selected_pen": selected_pen})


@login_required
def create_post(request):
    profile = UserProfile.objects.get(user=request.user)
    selected_pen = PenName.objects.get(pk=profile.selected_pen_name_id)
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            post = form.save(commit=False)
            post.pen_name = selected_pen
            if not post.published_at and post.visibility == Post.Visibility.PUBLIC:
                post.published_at = timezone.now()
            post.save()
            return redirect("post_list")
    else:
        form = PostForm(initial={"pen_name": selected_pen})
    return render(request, "blogging_services/posts/post_form.html", {"form": form})


class PostListView(ListView):
    template_name = "blogging_services/posts/post_list.html"

    def get_queryset(self):
        base_query_set = Post.objects.select_related("pen_name").filter(
            published_at__lte=timezone.now(),
            pen_name__status=PenName.Status.ACTIVE,
        )
        if self.request.user.is_authenticated:
            return base_query_set.filter(
                visibility__in=[Post.Visibility.PUBLIC, Post.Visibility.LOGGED_IN]
            )
        return base_query_set.filter(visibility=Post.Visibility.PUBLIC)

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
