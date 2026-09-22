from datetime import timedelta

from blogging_platform.utils import safe_redirect
from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.db import transaction
from django.shortcuts import get_object_or_404, render
from django.utils import timezone

from .forms import PenNameForm, UserRegisterForm
from .models import PenName, UserProfile


def register(request):
    next_url = request.GET.get("next") or request.POST.get("next")
    if request.method == "POST":
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return safe_redirect(request, "discover")
    else:
        form = UserRegisterForm()
    return render(
        request, "registration/register.html", {"form": form, "next": next_url}
    )


@login_required
def select_pen_name(request):
    if request.method == "POST":
        pen_name_id = request.POST.get("pen_name_id")
        profile = UserProfile.objects.get(user=request.user)
        if pen_name_id not in profile.pen_name_ids:
            raise PermissionDenied
        pen_name = get_object_or_404(
            PenName, id=pen_name_id, status=PenName.Status.ACTIVE
        )
        profile.selected_pen_name_id = str(pen_name.pk)
        profile.save()
    return safe_redirect(request, "index")


@login_required
def create_pen_name(request):
    if request.method == "POST":
        form = PenNameForm(request.POST)
        if form.is_valid():
            with transaction.atomic():
                profile = (
                    UserProfile.objects.select_for_update()
                    .select_related("plan")
                    .get(user=request.user)
                )
                ids = profile.pen_name_ids
                if len(ids) >= profile.plan.max_slots:
                    form.add_error(
                        None,
                        f"{profile.plan.tier} limit {profile.plan.max_slots} reached",
                    )
                    return render(request, "users/pen_name_form.html", {"form": form})
                pen_name = PenName.objects.create(
                    nickname=form.cleaned_data["nickname"],
                    follow_privacy=form.cleaned_data["follow_privacy"],
                    message_privacy=form.cleaned_data["message_privacy"],
                    status=PenName.Status.ACTIVE,
                )
                profile.pen_name_ids = ids + [str(pen_name.pk)]
                if not profile.selected_pen_name_id:
                    profile.selected_pen_name_id = str(pen_name.pk)
                profile.save()
            return safe_redirect(request, "discover")
    else:
        form = PenNameForm()
    return render(request, "users/pen_name_form.html", {"form": form})


@login_required
def deactivate_pen_name(request, pk):
    with transaction.atomic():
        profile = UserProfile.objects.select_for_update().get(user=request.user)
        if str(pk) not in profile.pen_name_ids:
            raise PermissionDenied
        # TODO: Consider the case where the user wants to delete all pen names and start fresh?
        if profile.selected_pen_name_id == str(pk):
            raise PermissionDenied("cannot delete selected pen name - switch first")
        PenName.objects.filter(pk=pk).update(
            status=PenName.Status.PENDING_DELETION,
            deletion_scheduled_at=timezone.now() + timedelta(days=30),
        )
    return safe_redirect(request, "discover")


@login_required
def recover_pen_name(request, pk):
    pen_name = get_object_or_404(PenName, pk=pk, status=PenName.Status.PENDING_DELETION)
    profile = UserProfile.objects.get(user=request.user)
    if str(pk) not in profile.pen_name_ids:
        raise PermissionDenied
    pen_name.status = PenName.Status.ACTIVE
    pen_name.deletion_scheduled_at = None
    pen_name.save()
    return safe_redirect(request, "discover")
