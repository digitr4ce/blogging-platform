from django.contrib import messages
from django.shortcuts import redirect
from django.urls import reverse

from .exceptions import PenNameRequired


class PenRedirectMiddleware:
    """Catch PenNameRequired from guarded views and redirect to pen creation."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        return self.get_response(request)

    def process_exception(self, request, exception):
        if isinstance(exception, PenNameRequired):
            messages.info(request, "Create or select a pen name to continue.")
            return redirect(f"{reverse('create_pen_name')}?next={request.path}")
        return None
