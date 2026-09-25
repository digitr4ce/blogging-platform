from typing import ClassVar

from blogging_platform.utils import sanitize_and_validate
from django import forms
from django.utils.text import slugify
from social.models import Tag

from .models import Post


class PostForm(forms.ModelForm):
    tags = forms.CharField(
        required=False,
        help_text="Press Enter to add - comma also works without JS (e.g. philosophy, essays).",
        widget=forms.TextInput(
            attrs={
                "placeholder": "philosophy, essays",
                "autocomplete": "off",
                "x-model": "raw",
                "x-init": "raw = $el.value",
                "@keydown.enter.prevent": "addDelimiter()",
                "@keydown.,.prevent": "addDelimiter()",
            }
        ),
    )

    class Meta:
        model = Post
        fields: ClassVar[list[str]] = [
            "title",
            "slug",
            "description",
            "content",
            "visibility",
            "published_at",
        ]
        widgets: ClassVar[dict] = {
            "published_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }

    def clean_content(self):
        content = self.cleaned_data.get("content", "")
        field = Post._meta.get_field("content")
        return sanitize_and_validate(content, sanitizer=field.sanitize)

    def clean_tags(self):
        raw = self.cleaned_data.get("tags", "")
        tags = []
        for tag_text in raw.split(","):
            stripped = tag_text.strip()
            if not stripped:
                continue
            slug = slugify(stripped).lower()[:64]
            if not slug:
                continue
            tags.append(slug)
        return list(dict.fromkeys(tags))

    def save(self, commit=True):
        post = super().save(commit=commit)
        tag_names = self.cleaned_data.get("tags", [])
        tags_to_create = []
        for tag_name in tag_names:
            tags_to_create.append(Tag(name=tag_name))
        Tag.objects.bulk_create(tags_to_create, ignore_conflicts=True)
        post.tags.set(Tag.objects.filter(name__in=tag_names))
        Tag.objects.filter(posttag__isnull=True).delete()
        return post

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False
        self.fields[
            "slug"
        ].help_text = "Leave blank to auto-generate from title (unique per pen name)."
        self.fields["published_at"].required = False
        self.fields[
            "published_at"
        ].help_text = (
            "Leave blank for draft (not visible) or set future date for scheduling."
        )
        if self.instance and self.instance.pk:
            existing_tag_names = list(self.instance.tags.values_list("name", flat=True))
            if existing_tag_names and not self.initial.get("tags"):
                self.initial["tags"] = ", ".join(existing_tag_names)
