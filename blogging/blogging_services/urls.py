from django.urls import path

from . import views

urlpatterns = [
    path("", views.index, name="index"),
    path("blog/", views.PostListView.as_view(), name="post_list"),
    path("ocr/", views.ocr, name="ocr"),
    path("upload/", views.inspect_image_view, name="inspect_image"),
    path("coin-flip/", views.coin_flip, name="coin_flip"),
    path("<int:pk>/", views.PostDetailView.as_view(), name="post_detail"),
    path("editor/", views.create_post, name="create_post")
]
