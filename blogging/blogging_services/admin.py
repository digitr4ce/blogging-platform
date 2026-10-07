import logging

from django.contrib import admin
from django.db import transaction
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path, reverse

from users.models import SecurityLog

from .models import Post

logger = logging.getLogger(__name__)


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = (
        "title",
        "pen_name",
        "visibility",
        "slug",
        "published_at",
        "created_at",
    )
    list_filter = ("visibility", "pen_name__status")
    prepopulated_fields = {"slug": ("title",)}
    readonly_fields = ("created_at", "updated_at")
    change_form_template = "admin/blogging_services/post/change_form.html"
    actions = []

    ALL_FIELDS = (
        "title",
        "pen_name",
        "visibility",
        "slug",
        "description",
        "content",
        "published_at",
        "created_at",
        "updated_at",
        "tags",
    )

    class Media:
        css = {"all": ("blogging_services/admin_security_edit.css",)}

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_change_permission(self, request, obj=None):
        if getattr(request, "_is_edit_logged", False) and request.user.is_superuser:
            return True
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        if getattr(request, "_is_edit_logged", False) and request.user.is_superuser:
            return ("created_at", "updated_at")
        return self.ALL_FIELDS

    def get_urls(self):
        urls = super().get_urls()
        custom = [
            path(
                "<path:object_id>/edit-logged/",
                self.admin_site.admin_view(self.edit_logged_view),
                name="blogging_services_post_edit_logged",
            ),
        ]
        return custom + urls

    def edit_logged_view(self, request, object_id):
        if not request.user.is_active or not request.user.is_superuser:
            raise Http404("Only superuser may edit posts")
        get_object_or_404(Post, pk=object_id)
        request._is_edit_logged = True
        return self.changeform_view(
            request, object_id, form_url="", extra_context={"is_edit_logged": True}
        )

    def _create_security_log(self, request, obj):
        try:
            SecurityLog.objects.create(
                actor=request.user,
                target_user=request.user,
                pen_name=obj.pen_name,
                action="admin_post_edit_logged",
                reason=f"Edited post {obj.pk} via edit-logged",
                target_url=reverse(
                    "admin:blogging_services_post_change", args=[obj.pk]
                ),
            )
        except Exception:
            logger.exception("Failed to create SecurityLog for post edit")

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if getattr(request, "_is_edit_logged", False) and change:
            transaction.on_commit(lambda: self._create_security_log(request, obj))

    def change_view(self, request, object_id, form_url="", extra_context=None):
        extra_context = extra_context or {}
        obj = self.get_object(request, object_id)
        if obj:
            edit_url = reverse(
                "admin:blogging_services_post_edit_logged", args=[obj.pk]
            )
            extra_context["edit_logged_url"] = edit_url
            extra_context["show_edit_logged_button"] = request.user.is_superuser
        return super().change_view(
            request, object_id, form_url, extra_context=extra_context
        )
