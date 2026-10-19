from django.urls import path

from . import views

app_name = "social"

urlpatterns = [
    path(
        "pen/<str:pen_name_slug>/follow/", views.follow_pen_name, name="follow_pen_name"
    ),
    path(
        "pen/<str:pen_name_slug>/unfollow/",
        views.unfollow_pen_name,
        name="unfollow_pen_name",
    ),
    path("pen/<str:pen_name_slug>/block/", views.block_pen_name, name="block_pen_name"),
    path(
        "pen/<str:pen_name_slug>/unblock/",
        views.unblock_pen_name,
        name="unblock_pen_name",
    ),
    path("pen/<str:pen_name_slug>/mute/", views.mute_pen_name, name="mute_pen_name"),
    path(
        "pen/<str:pen_name_slug>/unmute/", views.unmute_pen_name, name="unmute_pen_name"
    ),
    path("tags/<slug:tag>/subscribe/", views.subscribe_tag, name="tag_subscribe"),
    path("tags/<slug:tag>/unsubscribe/", views.unsubscribe_tag, name="tag_unsubscribe"),
    path("requests/", views.FollowRequestListView.as_view(), name="follow_requests"),
    path(
        "requests/<uuid:request_id>/accept/",
        views.accept_request,
        name="accept_request",
    ),
    path(
        "requests/<uuid:request_id>/decline/",
        views.decline_request,
        name="decline_request",
    ),
    path(
        "requests/<uuid:request_id>/disallow/",
        views.disallow_request,
        name="disallow_request",
    ),
    path("blocks/", views.BlockListView.as_view(), name="block_list"),
    path("mutes/", views.MuteListView.as_view(), name="mute_list"),
    path("settings/", views.settings_view, name="settings"),
    path("settings/profile/", views.profile_settings_view, name="profile_settings"),
    path("notifications/", views.NotificationsView.as_view(), name="notifications"),
    path("inbox/", views.inbox_list, name="inbox_list"),
    path("inbox/<uuid:conv_id>/", views.inbox_detail, name="inbox_detail"),
    path("inbox/<uuid:conv_id>/reply/", views.reply_message, name="inbox_reply"),
    path(
        "inbox/start/<str:pen_name_slug>/",
        views.start_conversation,
        name="inbox_start",
    ),
    path(
        "comments/post/<int:post_id>/",
        views.comment_create,
        name="comment_create",
    ),
    path(
        "comments/<uuid:comment_id>/delete/",
        views.comment_delete,
        name="comment_delete",
    ),
]
