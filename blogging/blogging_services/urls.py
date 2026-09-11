from django.urls import path
from django.views.generic import RedirectView

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("blog/", views.PostListView.as_view(), name="post_list"),
    path("editor/", views.create_post, name="create_post"),
    path("<str:pen_slug>/", views.PenNameProfileView.as_view(), name="pen_profile"),
    path("<str:pen_slug>/<slug:slug>/", views.PostDetailView.as_view(), name="post_detail"),
]
