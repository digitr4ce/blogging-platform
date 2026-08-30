from django.urls import path

from .views import create_pen_name, register, select_pen_name

urlpatterns = [
    path("register/", register, name="register"),
    path("pen-names/select/", select_pen_name, name="select_pen_name"),
    path("pen-names/create/", create_pen_name, name="create_pen_name"),
]
