from typing import ClassVar

from django import forms
from django.contrib.auth.forms import UserCreationForm
from django.utils.text import slugify

from .models import PenName, User


class UserRegisterForm(UserCreationForm):
    # TODO: add pen_name field on registration
    class Meta:
        model = User
        fields: ClassVar[list[str]] = ["username"]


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


class PenNameForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields: ClassVar[list[str]] = ["nickname", "follow_privacy", "message_privacy"]

    def clean_nickname(self):
        nickname = self.cleaned_data.get("nickname", "")

        if slugify(nickname).lower() in RESERVED_NICKNAMES:
            raise forms.ValidationError("This nickname is reserved.")
        return nickname
