from typing import ClassVar

from django.db import models
from django.urls import reverse
from django.utils.text import slugify
from django_prose_editor.fields import ProseEditorField


class Post(models.Model):
    class Visibility(models.TextChoices):
        PRIVATE = "private", "Private"
        LOGGED_IN = "logged_in", "Logged-in"
        PUBLIC = "public", "Public"
        PENDING_REVIEW = "pending_review", "Pending Review"

    pen_name = models.ForeignKey(
        "users.PenName",
        on_delete=models.PROTECT,
        related_name="posts",
    )
    slug = models.SlugField(max_length=140, db_index=True, blank=True)
    visibility = models.CharField(
        max_length=16,
        choices=Visibility.choices,
        default=Visibility.PUBLIC,
        db_index=True,
    )
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=100)
    content = ProseEditorField(
        extensions={
            "Bold": True,
            "Italic": True,
            "Heading": True,
            "BulletList": True,
            "OrderedList": True,
            "ListItem": True,
            "Link": True,
            "CodeBlock": True,
            "Blockquote": True,
        },
        sanitize=True,
    )
    created_at = models.DateTimeField(auto_now_add=True, db_index=True)
    updated_at = models.DateTimeField(auto_now=True)
    published_at = models.DateTimeField(null=True, blank=True, db_index=True)

    tags = models.ManyToManyField(
        "social.Tag",
        through="social.PostTag",
        related_name="posts",
        blank=True,
    )

    class Meta:
        ordering: ClassVar[list[str]] = ["-published_at", "-created_at"]
        constraints: ClassVar[list[models.UniqueConstraint]] = [
            models.UniqueConstraint(
                fields=["pen_name", "slug"],
                name="unique_pen_slug",
            ),
            models.UniqueConstraint(
                fields=["pen_name", "title"],
                name="unique_pen_title",
            ),
        ]
        indexes: ClassVar[list[models.Index]] = [
            models.Index(fields=["visibility", "-published_at"]),
        ]

    def save(self, *args, **kwargs):
        if not self.slug and self.title:
            self.slug = slugify(self.title)[:120]
        self.content = (
            type(self)._meta.get_field("content").sanitize(self.content or "")
        )
        super().save(*args, **kwargs)

    def get_absolute_url(self):
        return reverse(
            "post_detail",
            kwargs={"pen_name_slug": self.pen_name.nickname, "slug": self.slug},
        )

    def __str__(self):
        return self.title
