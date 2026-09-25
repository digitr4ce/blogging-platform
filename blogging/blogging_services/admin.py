import logging

from django.contrib import admin
from django.http import Http404
from django.shortcuts import get_object_or_404
from django.urls import path, reverse

from users.models import SecurityLog

from .models import Post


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

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_change_permission(self, request, obj=None):
        # Editing only via edit-logged view for superuser
        if (
            request.path.endswith("/edit-logged/")
            and request.user.is_active
            and request.user.is_superuser
        ):
            return True
        return False

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def get_readonly_fields(self, request, obj=None):
        # Normal change view is read-only; edit-logged is editable for superuser
        if request.path.endswith("/edit-logged/") and request.user.is_superuser:
            return ("created_at", "updated_at")
        return (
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
        # Reuse change view logic but with change permission temporarily true
        # Delegate to changeform_view with object_id and extra context
        return self.changeform_view(
            request, object_id, form_url="", extra_context={"is_edit_logged": True}
        )

    def save_model(self, request, obj, form, change):
        is_edit_logged = request.path.endswith("/edit-logged/")
        super().save_model(request, obj, form, change)
        if is_edit_logged and change:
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
                logging.exception("Failed to create SecurityLog for post edit")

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

    @admin.action(description="Hide posts (private)")
    def hide_posts(self, request, queryset):
        queryset.update(visibility=Post.Visibility.PRIVATE)

    @admin.action(description="Show posts (public)")
    def show_posts(self, request, queryset):
        queryset.update(visibility=Post.Visibility.PUBLIC)

    @admin.action(description="Make logged-in only")
    def make_logged_in(self, request, queryset):
        queryset.update(visibility=Post.Visibility.LOGGED_IN)
