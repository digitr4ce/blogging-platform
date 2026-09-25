from functools import wraps

from blogging_platform.utils import get_active_pen_name, redirect_to_pen_create


def with_selected_pen_name(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen_name = get_active_pen_name(request.user)
        if not actor_pen_name:
            return redirect_to_pen_create(request)
        return view_func(request, actor_pen_name, *args, **kwargs)

    return wrapper


class SelectedPenNameMixin:
    selected_pen_name = None

    def dispatch(self, request, *args, **kwargs):
        actor_pen_name = get_active_pen_name(request.user)
        if not actor_pen_name:
            return redirect_to_pen_create(request)
        self.selected_pen_name = actor_pen_name
        return super().dispatch(request, *args, **kwargs)
