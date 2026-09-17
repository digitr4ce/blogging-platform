from functools import wraps

from blogging_platform.utils import get_active_pen_name
from django.http import Http404

from social.models import FollowRequest


def is_disallowed(requester_pen_name, target_pen_name):
    return FollowRequest.objects.filter(
        requester=requester_pen_name,
        target=target_pen_name,
        status=FollowRequest.Status.DISALLOWED,
    ).exists()


def with_selected_pen_name(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen_name = get_active_pen_name(request.user)
        if not actor_pen_name:
            raise Http404("No pen_name selected")
        return view_func(request, actor_pen_name, *args, **kwargs)

    return wrapper


class SelectedPenNameMixin:
    selected_pen_name = None
    actor_pen_name = None

    def dispatch(self, request, *args, **kwargs):
        pen_name = get_active_pen_name(request.user)
        if not pen_name:
            raise Http404("No pen_name selected")
        self.selected_pen_name = pen_name
        self.actor_pen_name = pen_name
        return super().dispatch(request, *args, **kwargs)
