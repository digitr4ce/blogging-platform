from users.models import PenName


# TODO: pen_names decrypt + PenName query runs on every render.
# If hot path, move switcher to users/settings page and drop global processor.
def pen_names(request):
    if not request.user.is_authenticated:
        return {"pen_names": []}
    ids = request.user.profile.pen_name_ids
    return {"pen_names": PenName.objects.filter(pk__in=ids)}
