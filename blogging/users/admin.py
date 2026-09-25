import logging

from django.contrib import admin, messages
from django.contrib.admin.models import CHANGE, LogEntry
from django.contrib.auth.admin import UserAdmin
from django.contrib.contenttypes.models import ContentType
from django.shortcuts import render

from .models import MembershipPlan, PenName, SecurityLog, User, UserProfile

audit_logger = logging.getLogger("security.audit")


@admin.register(UserProfile)
class UserProfileAdmin(admin.ModelAdmin):
    list_display = ("user", "plan", "pen_name_count")
    exclude = ("pen_name_ids", "selected_pen_name_id")
    readonly_fields = ("pen_name_count",)

    @admin.display(description="Pen Names Used")
    def pen_name_count(self, obj):
        return len(obj.pen_name_ids or [])


@admin.register(PenName)
class PenNameAdmin(admin.ModelAdmin):
    list_display = ("nickname", "status", "display_nickname")
    list_filter = ("status",)
    actions = ["suspend_pen_names", "reveal_and_ban_owner"]

    def get_actions(self, request):
        actions = super().get_actions(request)
        if not request.user.is_superuser and "reveal_and_ban_owner" in actions:
            del actions["reveal_and_ban_owner"]
        return actions

    @admin.action(description="Suspend pen names")
    def suspend_pen_names(self, request, queryset):
        queryset.update(status=PenName.Status.SUSPENDED)

    @admin.action(description="[SUPERUSER] Reveal owner & ban account")
    def reveal_and_ban_owner(self, request, queryset):
        if not request.user.is_superuser:
            self.message_user(request, "Superuser required", level=messages.ERROR)
            return
        if not request.POST.get("confirmed"):
            return render(
                request,
                "admin/users/reveal_and_ban_confirm.html",
                {"pen_names": queryset, "action": "reveal_and_ban_owner"},
            )
        reason = request.POST.get("reason", "").strip()
        if not reason:
            self.message_user(
                request,
                "A reason is required to process the ban.",
                level=messages.ERROR,
            )
            return render(
                request,
                "admin/users/reveal_and_ban_confirm.html",
                {"pen_names": queryset, "action": "reveal_and_ban_owner"},
            )
        for pen_name in queryset:
            target_profile = None
            for profile in UserProfile.objects.iterator():
                if str(pen_name.pk) in (profile.pen_name_ids or []):
                    target_profile = profile
                    break
            user = target_profile.user
            if user.is_superuser:
                self.message_user(
                    request,
                    f"Cannot ban superuser {user.username}",
                    level=messages.ERROR,
                )
                continue
            if user.pk == request.user.pk:
                self.message_user(request, "Cannot ban yourself", level=messages.ERROR)
                continue
            if not user.is_active:
                SecurityLog.objects.create(
                    actor=request.user,
                    target_user=user,
                    pen_name=pen_name,
                    action="reveal_and_ban_failed",
                    reason=reason,
                )
                audit_logger.warning(
                    f"AUDIT FAILED: Superuser '{request.user.username}' ({request.user.pk}) attempted re-ban PenName '{pen_name.nickname}' ({pen_name.pk}) -> User '{user.username}' ({user.pk}) reason='{reason}' - USER IS ALREADY BANNED"
                )
                LogEntry.objects.create(
                    user_id=request.user.pk,
                    content_type_id=ContentType.objects.get_for_model(user).pk,
                    object_id=str(user.pk),
                    object_repr=str(user),
                    action_flag=CHANGE,
                    change_message=f"Failed ban PenName {pen_name.pk} - USER IS ALREADY BANNED reason={reason}",
                )
                self.message_user(
                    request,
                    f"USER IS ALREADY BANNED: {user.username}",
                    level=messages.ERROR,
                )
                continue
            user.is_active = False
            user.save(update_fields=["is_active"])
            SecurityLog.objects.create(
                actor=request.user,
                target_user=user,
                pen_name=pen_name,
                action="reveal_and_ban",
                reason=reason,
            )
            audit_logger.warning(
                f"AUDIT: Superuser '{request.user.username}' ({request.user.pk}) deanonymized PenName '{pen_name.nickname}' ({pen_name.pk}) to User '{user.username}' ({user.pk}) reason='{reason}' and banned"
            )
            LogEntry.objects.create(
                user_id=request.user.pk,
                content_type_id=ContentType.objects.get_for_model(user).pk,
                object_id=str(user.pk),
                object_repr=str(user),
                action_flag=CHANGE,
                change_message=f"Banned via reveal_and_ban PenName {pen_name.pk} reason={reason}",
            )
            self.message_user(
                request,
                f"Banned {user.username} via {pen_name.nickname}",
                level=messages.SUCCESS,
            )


@admin.register(SecurityLog)
class SecurityLogAdmin(admin.ModelAdmin):
    list_display = (
        "timestamp",
        "actor",
        "target_user",
        "pen_name",
        "action",
        "target_link",
    )
    readonly_fields = (
        "timestamp",
        "actor",
        "target_user",
        "pen_name",
        "action",
        "reason",
        "target_url",
        "target_link",
    )

    @admin.display(description="Target")
    def target_link(self, obj):
        if obj.target_url:
            from django.utils.html import format_html

            return format_html('<a href="{}">View target</a>', obj.target_url)
        return "—"

    list_filter = ("action",)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


admin.site.register(User, UserAdmin)
admin.site.register(MembershipPlan)
