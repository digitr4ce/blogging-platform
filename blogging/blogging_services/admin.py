from django.contrib import admin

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
    actions = ["hide_posts", "show_posts", "make_logged_in"]

    @admin.action(description="Hide posts (private)")
    def hide_posts(self, request, queryset):
        queryset.update(visibility=Post.Visibility.PRIVATE)

    @admin.action(description="Show posts (public)")
    def show_posts(self, request, queryset):
        queryset.update(visibility=Post.Visibility.PUBLIC)

    @admin.action(description="Make logged-in only")
    def make_logged_in(self, request, queryset):
        queryset.update(visibility=Post.Visibility.LOGGED_IN)
