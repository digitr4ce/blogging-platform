from django.contrib import admin

from .models import (
    Block,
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

    def delete_queryset(self, request, queryset):
        for follow in queryset:
            FollowRequest.objects.filter(
                requester=follow.follower,
                target=follow.following,
                status=FollowRequest.Status.ACCEPTED,
            ).delete()
        super().delete_queryset(request, queryset)

    def delete_model(self, request, obj):
        FollowRequest.objects.filter(
            requester=obj.follower,
            target=obj.following,
            status=FollowRequest.Status.ACCEPTED,
        ).delete()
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


@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ("id", "subject", "created_at", "updated_at")
    search_fields = ("subject",)

    def has_module_permission(self, request):
        # Private conversations are never exposed via Django admin — not even to superuser.
        return False

    def has_view_permission(self, request, obj=None):
        return False


@admin.register(ConversationParticipant)
class ConversationParticipantAdmin(admin.ModelAdmin):
    list_display = ("conversation", "pen_name", "last_read_at")

    def has_module_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return False


@admin.register(Message)
class MessageAdmin(admin.ModelAdmin):
    list_display = ("id", "conversation", "sender", "created_at")
    exclude = ("body",)
    readonly_fields = ()

    def has_module_permission(self, request):
        return False

    def has_view_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return False
