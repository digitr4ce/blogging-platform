from django import forms
from django.contrib.auth.forms import UserCreationForm

from .models import PenName, User


class UserRegisterForm(UserCreationForm):
    # TODO: add pen_name field on registration
    class Meta:
        model = User
        fields = ["username"]


class PenNameForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields = ["nickname"]
