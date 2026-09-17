from functools import wraps

from blogging_platform.utils import get_active_pen_name_or_404


def with_selected_pen_name(view_func):
    @wraps(view_func)
    def wrapper(request, *args, **kwargs):
        actor_pen_name = get_active_pen_name_or_404(request.user)
        return view_func(request, actor_pen_name, *args, **kwargs)

    return wrapper


class SelectedPenNameMixin:
    selected_pen_name = None

    def dispatch(self, request, *args, **kwargs):
        self.selected_pen_name = get_active_pen_name_or_404(request.user)
        return super().dispatch(request, *args, **kwargs)
