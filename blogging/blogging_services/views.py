from django.contrib.auth.decorators import login_required
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.views.generic import DetailView, ListView

from users.models import PenName, UserProfile

from .forms import PostForm
from .models import Post


@login_required
def index(request):
    return render(request, "blogging_services/index.html")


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
