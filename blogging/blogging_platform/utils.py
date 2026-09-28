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


def _resolve_selected_pen_name(request):
    """Return the active pen name or None. Single fetch shared by guards below."""
    return get_active_pen_name(request.user)


def pen_required(view_func):
    """Guard-only: anonymous passes through, authed users without a pen redirect."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        if request.user.is_authenticated and not _resolve_selected_pen_name(request):
            return redirect_to_pen_create(request)
        return view_func(request, *args, **kwargs)

    return wrapper


class PenRequiredMixin:
    """Guard-only mixin for pages with public/anonymous access. Exposes selected_pen_name (None for anonymous)."""

    selected_pen_name = None

    def dispatch(self, request, *args, **kwargs):
        resolved_pen_name = _resolve_selected_pen_name(request)
        if request.user.is_authenticated and not resolved_pen_name:
            return redirect_to_pen_create(request)
        self.selected_pen_name = resolved_pen_name
        return super().dispatch(request, *args, **kwargs)


def with_selected_pen_name(view_func):
    """Strict guard: injects actor_pen_name, redirects anyone without a pen (including anonymous)."""

    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen_name = _resolve_selected_pen_name(request)
        if not actor_pen_name:
            return redirect_to_pen_create(request)
        return view_func(request, actor_pen_name, *args, **kwargs)

    return wrapper


class SelectedPenNameMixin:
    """Strict mixin: requires a pen (including for anonymous), exposes self.selected_pen_name."""

    selected_pen_name = None

    def dispatch(self, request, *args, **kwargs):
        actor_pen_name = _resolve_selected_pen_name(request)
        if not actor_pen_name:
            return redirect_to_pen_create(request)
        self.selected_pen_name = actor_pen_name
        return super().dispatch(request, *args, **kwargs)


def sanitize_and_validate(body: str, *, sanitizer=None) -> str:
    cleaned = (sanitizer or nh3.clean)(body).strip()
    if not cleaned:
        raise forms.ValidationError("This field cannot be empty.")
    return cleaned
