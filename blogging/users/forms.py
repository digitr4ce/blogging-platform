from django import forms

from .models import PenName


class PenNameForm(forms.ModelForm):
    class Meta:
        model = PenName
        fields = ["nickname"]
