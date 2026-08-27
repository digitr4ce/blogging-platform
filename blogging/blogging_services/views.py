import hashlib
from random import choice
from django.http import HttpResponse, HttpResponseBadRequest
from django.shortcuts import redirect, render
from django.views.generic import ListView, DetailView
from .forms import PostForm
from .models import Post




def index(request):
    return render(request, "blogging_services/index.html")

def create_post(request):
    if request.method == "POST":
        form = PostForm(request.POST)
        if form.is_valid():
            form.save()
            return redirect("post_list")
    else:
        form = PostForm()
    return render(request, "blogging_services/add_post.html", {"form": form})

def ocr(request):
    return render(request, "blogging_services/ocr.html")

def coin_flip(request):
    outcome = choice(['Yes', 'No'])

    if outcome == "Yes":
        return HttpResponse("<p style='color: green;'><strong>YES</strong></p>")
    else:
        return HttpResponse("<p style='color: red;'><strong>NO</strong></p>")


def inspect_image_view(request):
    if request.method == "POST":
        if not request.FILES.get("image"):
            return HttpResponseBadRequest("Please upload an image file.")

        uploaded_file = request.FILES["image"]
        file_bytes = uploaded_file.read()

        sha256_hash = hashlib.sha256(file_bytes).hexdigest()
        size_kb = round(len(file_bytes) / 1024, 2)

        return render(
            request,
            "blogging_services/partials/_file_info.html",
            {
                "filename": uploaded_file.name,
                "content_type": uploaded_file.content_type,
                "size_kb": size_kb,
                "hash": sha256_hash,
            },
        )

    return render(request, "blogging_services/upload.html")

class PostListView(ListView):
    model = Post
    template_name = "blogging_services/post_list.html"

class PostDetailView(DetailView):
    model = Post
    template_name = "blogging_services/post_detail.html"
