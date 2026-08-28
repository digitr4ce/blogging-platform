from django.contrib.auth.decorators import login_required
from django.shortcuts import redirect, render

from .forms import PenNameForm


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
