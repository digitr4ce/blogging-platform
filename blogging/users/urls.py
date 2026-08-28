from django.urls import path

from .views import create_pen_name

urlpatterns = [
    path("pen-names/create/", create_pen_name, name="create_pen_name"),
]
