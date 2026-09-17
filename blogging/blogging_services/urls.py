from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("discover/", views.PostListView.as_view(), name="discover"),
    path("tags/", views.TagListView.as_view(), name="tag_list"),
    path("tags/<slug:tag>/", views.TagFeedView.as_view(), name="tag_feed"),
    path("editor/", views.create_post, name="create_post"),
    path(
        "<str:pen_name_slug>/", views.PenNameProfileView.as_view(), name="pen_profile"
    ),
    path(
        "<str:pen_name_slug>/<slug:slug>/",
        views.PostDetailView.as_view(),
        name="post_detail",
    ),
]
