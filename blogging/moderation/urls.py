from django.urls import path

from moderation.views import my_reports, report_target, view_beacon

app_name = "moderation"

urlpatterns = [
    path(
        "report/<str:target_type>/<str:target_id>/", report_target, name="report_target"
    ),
    path("beacon/<str:post_id>/", view_beacon, name="view_beacon"),
    path("my-reports/", my_reports, name="my_reports"),
]
