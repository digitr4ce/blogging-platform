from django.contrib import admin
from django.contrib.auth import get_user_model
from django.urls import reverse
from django.utils.html import format_html

from .models import (
    Block,
    Comment,
    Conversation,
    ConversationParticipant,
    Follow,
    FollowRequest,
    Message,
    Mute,
    PostTag,
    Tag,
    TopicSubscription,
)


@admin.register(Follow)
class FollowAdmin(admin.ModelAdmin):
    list_display = ("follower", "following", "created_at")
    list_filter = ("created_at",)

    @staticmethod
    def _delete_accepted_requests(follower, following):
        FollowRequest.objects.filter(
            requester=follower,
            target=following,
            status=FollowRequest.Status.ACCEPTED,
        ).delete()

    def delete_queryset(self, request, queryset):
        for follow in queryset:
            self._delete_accepted_requests(follow.follower, follow.following)
        super().delete_queryset(request, queryset)

    def delete_model(self, request, obj):
        self._delete_accepted_requests(obj.follower, obj.following)
        super().delete_model(request, obj)


@admin.register(FollowRequest)
class FollowRequestAdmin(admin.ModelAdmin):
    list_display = (
        "requester",
        "target",
        "status",
        "created_at",
        "expires_at",
        "attempt_count",
    )
    list_filter = ("status",)


@admin.register(Tag)
class TagAdmin(admin.ModelAdmin):
    list_display = ("name",)
    search_fields = ("name",)


@admin.register(PostTag)
class PostTagAdmin(admin.ModelAdmin):
    list_display = ("post", "tag")
    list_filter = ("tag__name",)


@admin.register(TopicSubscription)
class TopicSubscriptionAdmin(admin.ModelAdmin):
    list_display = ("pen_name", "tag", "created_at")
    list_filter = ("created_at",)


@admin.register(Block)
class BlockAdmin(admin.ModelAdmin):
    list_display = ("blocker", "blocked", "created_at")
    list_filter = ("created_at",)
    search_fields = ("blocker__nickname", "blocked__nickname")


@admin.register(Mute)
class MuteAdmin(admin.ModelAdmin):
    list_display = ("muter", "muted", "created_at")
    list_filter = ("created_at",)
    search_fields = ("muter__nickname", "muted__nickname")


class HiddenFromAdminMixin:
    def has_module_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return False


@admin.register(Conversation)
class ConversationAdmin(HiddenFromAdminMixin, admin.ModelAdmin):
    list_display = ("id", "subject", "created_at", "updated_at")
    search_fields = ("subject",)


@admin.register(ConversationParticipant)
class ConversationParticipantAdmin(HiddenFromAdminMixin, admin.ModelAdmin):
    list_display = ("conversation", "pen_name", "last_read_at")


@admin.register(Message)
class MessageAdmin(HiddenFromAdminMixin, admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "created_at")
    exclude = ("body",)

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Comment)
class CommentAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "post",
        "author",
        "depth",
        "is_deleted",
        "is_hidden",
        "created_at",
    )
    list_filter = ("is_hidden", "is_deleted", "created_at")
    search_fields = ("body",)
    exclude = ("owner_user_id",)
    readonly_fields = (
        "id",
        "post",
        "author",
        "parent",
        "thread_root",
        "depth",
        "body",
        "is_deleted",
        "is_hidden",
        "created_at",
    )

    @admin.display(description="Owner account")
    def owner_account(self, obj):
        owner_user = get_user_model().objects.filter(pk=obj.owner_user_id).first()
        if owner_user is None:
            return "Account deleted"
        return format_html(
            '<a href="{}">{}</a>',
            reverse("admin:users_user_change", args=[owner_user.pk]),
            owner_user.username,
        )

    def get_readonly_fields(self, request, obj=None):
        readonly_fields = list(super().get_readonly_fields(request, obj))
        if request.user.is_superuser:
            readonly_fields.append("owner_account")
        return readonly_fields

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser
