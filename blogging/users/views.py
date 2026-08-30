from django.contrib.auth import login
from django.contrib.auth.decorators import login_required
from django.shortcuts import get_object_or_404, redirect, render

from .models import PenName

from .forms import PenNameForm, UserRegisterForm


def register(request):
    next_url = request.GET.get("next") or request.POST.get("next")
    if request.method == "POST":
        form = UserRegisterForm(request.POST)
        if form.is_valid():
            user = form.save()
            login(request, user)
            return redirect(next_url or "post_list")
    else:
        form = UserRegisterForm()
    return render(request, "registration/register.html", {"form": form, "next": next_url})


@login_required
def select_pen_name(request):
    if request.method == "POST":
        pen_name = get_object_or_404(PenName, id=request.POST.get("pen_name_id"), user=request.user)
        request.user.selected_pen_name = pen_name
        request.user.save()
    return redirect(request.POST.get("next") or "index")


@login_required
def create_pen_name(request):
    if request.method == "POST":
        form = PenNameForm(request.POST)
        if form.is_valid():
            pen_name = form.save(commit=False)
            pen_name.user = request.user
            pen_name.save()
            if not request.user.selected_pen_name:
                request.user.selected_pen_name = pen_name
                request.user.save()
            return redirect("post_list")
    else:
        form = PenNameForm()
    return render(request, "users/pen_name_form.html", {"form": form})
