from django import forms

from blogging_platform.utils import sanitize_and_validate


class ReportForm(forms.Form):
    reason = forms.CharField(
        max_length=2000,
        widget=forms.Textarea(
            attrs={"rows": 4, "placeholder": "Reason for reporting (max 2000)"}
        ),
        required=True,
    )
    target_url = forms.CharField(
        max_length=512, required=False, widget=forms.HiddenInput
    )

    def clean_reason(self):
        reason = self.cleaned_data.get("reason", "")
        return sanitize_and_validate(reason)

    def clean_target_url(self):
        url = self.cleaned_data.get("target_url", "")
        return (url or "").strip()[:512]
