from typing import ClassVar

from allauth.account.forms import SignupForm as AllauthSignupForm
from django import forms
from django.db import transaction
from django.utils.text import slugify

from .models import PenName, UserProfile


RESERVED_NICKNAMES = {
    "blog",
    "editor",
    "tags",
    "social",
    "users",
    "accounts",
    "inbox",
    "discover",
    "admin",
}


class SignupForm(AllauthSignupForm):
    pen_name = forms.CharField(
        max_length=255,
        label="Pen name",
        help_text="This is the public name readers will see. Later you may create more pen names.",
    )
    field_order = ["username", "email", "pen_name", "password1", "password2"]

    def clean_pen_name(self):
        nickname = self.cleaned_data["pen_name"].strip()

        if not nickname:
            raise forms.ValidationError("This field is required.")
        if slugify(nickname).lower() in RESERVED_NICKNAMES:
            raise forms.ValidationError("This pen name is reserved.")
        if PenName.objects.filter(nickname=nickname).exists():
            raise forms.ValidationError("This pen name is already taken.")
        return nickname

    @transaction.atomic
    def save(self, request):
        user = super().save(request)
        pen_name = PenName.objects.create(
            nickname=self.cleaned_data["pen_name"],
            status=PenName.Status.ACTIVE,
        )
        profile, _ = UserProfile.objects.get_or_create(user=user)
        profile.pen_name_ids = [str(pen_name.pk)]
        profile.selected_pen_name_id = str(pen_name.pk)
        profile.save(update_fields=["pen_name_ids", "selected_pen_name_id"])
        return user


class PenNameForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields: ClassVar[list[str]] = ["nickname", "follow_privacy", "message_privacy"]

    def clean_nickname(self):
        nickname = self.cleaned_data.get("nickname", "")

        if slugify(nickname).lower() in RESERVED_NICKNAMES:
            raise forms.ValidationError("This nickname is reserved.")
        return nickname
