from django.contrib import admin

from .models import Block, Follow, FollowRequest, Mute, PostTag, Tag, TopicSubscription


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
