from typing import ClassVar

from blogging_platform.utils import sanitize_and_validate
from django import forms
from users.models import PenName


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
