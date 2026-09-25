import nh3
from functools import wraps

from django import forms
from django.contrib import messages
from django.http import Http404
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils.encoding import iri_to_uri
from django.utils.http import url_has_allowed_host_and_scheme
from users.models import PenName, UserProfile


def safe_redirect(request, fallback="/"):
    next_url = request.POST.get("next") or request.GET.get("next")
    if next_url and url_has_allowed_host_and_scheme(
        next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()
    ):
        return redirect(iri_to_uri(next_url))
    return redirect(fallback)


def render_htmx_or_redirect(request, template, context, fallback="/"):
    if request.htmx:
        return render(request, template, context)
    return safe_redirect(request, fallback)


def get_active_pen_name(user):
    if not user or not getattr(user, "is_authenticated", False):
        return None
    profile = UserProfile.objects.filter(user=user).first()
    if not profile or not profile.selected_pen_name_id:
        return None
    return PenName.objects.filter(
        pk=profile.selected_pen_name_id, status=PenName.Status.ACTIVE
    ).first()


def get_active_pen_name_or_404(user):
    pen_name = get_active_pen_name(user)
    if not pen_name:
        raise Http404("No pen_name selected")
    return pen_name


def redirect_to_pen_create(request):
    messages.info(request, "Create or select a pen name to continue.")
    return redirect(f"{reverse('create_pen_name')}?next={request.path}")


def pen_required(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and not get_active_pen_name(request.user):
            return redirect_to_pen_create(request)
        return view_func(request, *args, **kwargs)

    return wrapper


class PenRequiredMixin:
    def dispatch(self, request, *args, **kwargs):
        if request.user.is_authenticated and not get_active_pen_name(request.user):
            return redirect_to_pen_create(request)
        return super().dispatch(request, *args, **kwargs)


def sanitize_and_validate(body: str, *, sanitizer=None) -> str:
    cleaned = (sanitizer or nh3.clean)(body).strip()
    if not cleaned:
        raise forms.ValidationError("This field cannot be empty.")
    return cleaned
