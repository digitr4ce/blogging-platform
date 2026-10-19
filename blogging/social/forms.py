from typing import ClassVar

from blogging_platform.utils import sanitize_and_validate
from django import forms
from users.models import PenName, UserProfile


class CommentForm(forms.Form):
    body = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Write a comment..."}),
        max_length=5000,
    )
    parent = forms.UUIDField(required=False, widget=forms.HiddenInput)
    identity = forms.ChoiceField()

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.pen_names = []
        profile = None
        if user and user.is_authenticated:
            profile = UserProfile.objects.filter(user=user).first()
        if profile:
            self.pen_names = list(
                PenName.objects.filter(
                    pk__in=profile.pen_name_ids or [],
                    status=PenName.Status.ACTIVE,
                ).order_by("nickname")
            )
        self.fields["identity"].choices = [
            (str(pen_name.pk), pen_name.nickname) for pen_name in self.pen_names
        ]
        if self.is_bound or not self.pen_names:
            return
        selected_pen_name_id = str(profile.selected_pen_name_id or "")
        pen_name_ids = {str(pen_name.pk) for pen_name in self.pen_names}
        self.initial["identity"] = (
            selected_pen_name_id
            if selected_pen_name_id in pen_name_ids
            else str(self.pen_names[0].pk)
        )

    def clean_body(self):
        return sanitize_and_validate(self.cleaned_data.get("body", ""))

    def clean_identity(self):
        identity = self.cleaned_data.get("identity", "")
        valid_ids = {str(pen_name.pk) for pen_name in self.pen_names}
        if identity not in valid_ids:
            raise forms.ValidationError("Choose an active pen name from your vault.")
        return identity


class MessageForm(forms.Form):
    body = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Write a message..."}),
        max_length=5000,
    )
    parent = forms.UUIDField(required=False, widget=forms.HiddenInput)

    def clean_body(self):
        return sanitize_and_validate(self.cleaned_data.get("body", ""))


class ConversationStartForm(forms.Form):
    subject = forms.CharField(
        max_length=255,
        required=False,
        widget=forms.TextInput(attrs={"placeholder": "Subject (optional)"}),
    )
    body = forms.CharField(
        widget=forms.Textarea(attrs={"rows": 4, "placeholder": "Write a message..."}),
        max_length=5000,
    )

    def clean_body(self):
        return sanitize_and_validate(self.cleaned_data.get("body", ""))


class PenNamePrivacyForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields: ClassVar[list[str]] = ["follow_privacy", "message_privacy"]


class PenNameProfileForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields: ClassVar[list[str]] = ["bio"]
        widgets: ClassVar[dict] = {
            "bio": forms.Textarea(attrs={"rows": 3, "maxlength": 500}),
        }
