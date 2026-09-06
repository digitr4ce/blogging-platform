from django.contrib import admin

from .models import Post


@admin.register(Post)
class PostAdmin(admin.ModelAdmin):
    list_display = ("title", "pen_name", "is_visible")
    list_filter = ("is_visible", "pen_name__status")
    actions = ["hide_posts", "show_posts"]

    @admin.action(description="Hide posts")
    def hide_posts(self, request, queryset):
        queryset.update(is_visible=False)

    @admin.action(description="Show posts")
    def show_posts(self, request, queryset):
        queryset.update(is_visible=True)
