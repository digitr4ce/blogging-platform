from django.urls import path

from . import views

app_name = "social"

urlpatterns = [
    path("pen/<str:pen_slug>/follow/", views.follow_pen, name="follow_pen"),
    path("pen/<str:pen_slug>/unfollow/", views.unfollow_pen, name="unfollow_pen"),
    path("tags/<slug:tag>/subscribe/", views.subscribe_tag, name="tag_subscribe"),
    path("tags/<slug:tag>/unsubscribe/", views.unsubscribe_tag, name="tag_unsubscribe"),
    path("requests/", views.FollowRequestListView.as_view(), name="follow_requests"),
    path("requests/<uuid:request_id>/accept/", views.accept_request, name="accept_request"),
    path("requests/<uuid:request_id>/decline/", views.decline_request, name="decline_request"),
    path("requests/<uuid:request_id>/disallow/", views.disallow_request, name="disallow_request"),
]
