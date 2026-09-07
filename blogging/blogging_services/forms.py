from django import forms

from .models import Post


class PostForm(forms.ModelForm):
    class Meta:
        model = Post
        fields = ["title", "slug", "description", "content", "visibility", "published_at"]
        widgets = {
            "published_at": forms.DateTimeInput(attrs={"type": "datetime-local"}),
        }

    def clean_content(self):
        content = self.cleaned_data.get("content", "")
        field = Post._meta.get_field("content")
        return field.sanitize(content)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["slug"].required = False
        self.fields["slug"].help_text = "Leave blank to auto-generate from title (unique per pen name)."
        self.fields["published_at"].required = False
        self.fields["published_at"].help_text = "Leave blank for draft (not visible) or set future date for scheduling."
