from django.contrib.auth.decorators import login_required
from django.contrib.auth.mixins import LoginRequiredMixin
from django.shortcuts import redirect, render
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
            post.save()
            return redirect("post_list")
    else:
        form = PostForm(initial={"pen_name": selected_pen})
    return render(request, "blogging_services/posts/post_form.html", {"form": form})


class PostListView(LoginRequiredMixin, ListView):
    queryset = Post.objects.filter(is_visible=True).select_related("pen_name")
    template_name = "blogging_services/posts/post_list.html"


class PostDetailView(LoginRequiredMixin, DetailView):
    queryset = Post.objects.filter(is_visible=True).select_related("pen_name")
    template_name = "blogging_services/posts/post_detail.html"
