import logging

from django.contrib import admin
from django.contrib.admin import SimpleListFilter
from django.shortcuts import render
from django.urls import reverse
from django.utils import timezone
from django.utils.html import format_html
from django.utils.safestring import mark_safe
from django.contrib import messages as admin_messages
from django.contrib.admin.helpers import ACTION_CHECKBOX_NAME

from blogging_services.models import Post
from moderation.models import (
    HiddenQueue,
    ModerationSettings,
    PenNameReputation,
    PostView,
    Report,
    VisibleQueue,
)
from moderation.services import (
    apply_report_visibility_action,
    is_post_above_hide_threshold,
    send_reporter_notification,
    bayesian_ratio,
    estimate_reading_time,
    fetch_report_target,
)
from social.models import Comment, Follow
from users.models import SecurityLog

logger = logging.getLogger(__name__)


def _get_report_target_admin_url(report):
    fallback_url = report.target_url or ""
    if report.target_type == Report.TargetType.POST:
        reported_post = fetch_report_target(report.target_type, report.target_id)
        if reported_post is None:
            return fallback_url
        return reverse("admin:blogging_services_post_change", args=[reported_post.pk])
    if report.target_type == Report.TargetType.PEN_NAME:
        reported_pen_name = fetch_report_target(report.target_type, report.target_id)
        if reported_pen_name is None:
            return fallback_url
        return reverse("admin:users_penname_change", args=[reported_pen_name.pk])
    if report.target_type == Report.TargetType.COMMENT:
        reported_comment = fetch_report_target(report.target_type, report.target_id)
        if reported_comment is None:
            return fallback_url
        return reverse("admin:social_comment_change", args=[reported_comment.pk])
    return fallback_url


def _get_pending_reports_for_target(target_type, target_id):
    return Report.objects.filter(
        target_type=target_type,
        target_id=str(target_id),
        status=Report.Status.PENDING,
    )


def _get_hidden_post_id_set():
    return {
        str(post_id)
        for post_id in Post.objects.filter(
            visibility=Post.Visibility.PENDING_REVIEW
        ).values_list("id", flat=True)
    }


def _get_hidden_comment_id_set():
    return {
        str(comment_id)
        for comment_id in Comment.objects.filter(is_hidden=True).values_list(
            "id", flat=True
        )
    }


def _get_resolvable_reports(report_queryset, target_status):
    resolvable_report_queryset = report_queryset.select_related("reporter")
    if target_status == Report.Status.DISMISSED:
        return resolvable_report_queryset
    return resolvable_report_queryset.filter(status=Report.Status.PENDING)


def _is_hidden_report(
    pending_report, hidden_post_id_set, hidden_comment_id_set, hide_score_threshold
):
    if pending_report.auto_flagged:
        return True
    if pending_report.target_type == Report.TargetType.COMMENT:
        return str(pending_report.target_id) in hidden_comment_id_set
    if pending_report.target_type != Report.TargetType.POST:
        return False
    if str(pending_report.target_id) in hidden_post_id_set:
        return True
    above_threshold = is_post_above_hide_threshold(
        pending_report.target_id, hide_score_threshold
    )
    if above_threshold is None:
        logger.debug(
            "Queue report %s has missing post %s",
            pending_report.pk,
            pending_report.target_id,
        )
        return False
    return above_threshold


class TargetTypeFilter(SimpleListFilter):
    title = "target type"
    parameter_name = "target_type"

    def lookups(self, request, model_admin):
        return Report.TargetType.choices

    def queryset(self, request, queryset):
        if self.value():
            return queryset.filter(target_type=self.value())
        return queryset


class AutoFlaggedFilter(SimpleListFilter):
    title = "auto flagged"
    parameter_name = "auto_flagged"

    def lookups(self, request, model_admin):
        return (("1", "auto"), ("0", "manual"))

    def queryset(self, request, queryset):
        if self.value() == "1":
            return queryset.filter(auto_flagged=True)
        if self.value() == "0":
            return queryset.filter(auto_flagged=False)
        return queryset


class StaffViewChangeMixin:
    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff


@admin.register(Report)
class ReportAdmin(StaffViewChangeMixin, admin.ModelAdmin):
    class Media:
        css = {"all": ("moderation/admin_reports.css",)}

    list_display = (
        "short_id",
        "reporter",
        "target_display",
        "status",
        "auto_flagged",
        "reports_on_target",
        "signal_display",
        "created_at",
        "solved_by",
    )
    list_filter = ("status", TargetTypeFilter, AutoFlaggedFilter, "created_at")
    search_fields = ("reason", "target_snapshot")
    readonly_fields = (
        "id",
        "reporter",
        "target_type",
        "target_id",
        "target_url",
        "target_snapshot",
        "reason",
        "status",
        "auto_flagged",
        "moderator_decision",
        "moderator_notes",
        "solved_by",
        "solved_at",
        "created_at",
        "updated_at",
    )
    fields = readonly_fields
    actions = [
        "approve_reports",
        "hide_reports",
        "dismiss_reports",
        "approve_and_notify",
        "hide_and_notify",
        "dismiss_and_notify",
    ]

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def _log_report_delete(self, request, obj):
        target_admin_url = _get_report_target_admin_url(obj)
        SecurityLog.objects.create(
            actor=request.user,
            target_user=request.user,
            pen_name=obj.reporter,
            action="report_deleted",
            reason=f"Deleted report {obj.pk} ({obj.target_type}:{str(obj.target_id)[:8]}): {obj.reason[:200]}",
            target_url=target_admin_url[:512],
        )

    def delete_queryset(self, request, queryset):
        for obj in queryset:
            self._log_report_delete(request, obj)
        return super().delete_queryset(request, queryset)

    def delete_model(self, request, obj):
        self._log_report_delete(request, obj)
        return super().delete_model(request, obj)

    @admin.display(description="ID")
    def short_id(self, obj):
        return str(obj.id)[:8]

    @admin.display(description="Target")
    def target_display(self, obj):
        if obj.target_type == Report.TargetType.POST:
            reported_post = fetch_report_target(obj.target_type, obj.target_id)
            if reported_post is None:
                return format_html("post #{}", str(obj.target_id)[:8])
            post_change_url = reverse(
                "admin:blogging_services_post_change", args=[reported_post.pk]
            )
            return format_html(
                '<a href="{}">{} / {}</a>',
                post_change_url,
                reported_post.pen_name.nickname,
                reported_post.title[:40],
            )
        if obj.target_type == Report.TargetType.PEN_NAME:
            reported_pen_name = fetch_report_target(obj.target_type, obj.target_id)
            if reported_pen_name is None:
                return format_html("pen #{}", str(obj.target_id)[:8])
            return format_html("pen: {}", reported_pen_name.nickname)
        if obj.target_type == Report.TargetType.CONVERSATION:
            return format_html("conv #{}", str(obj.target_id)[:8])
        if obj.target_type == Report.TargetType.COMMENT:
            reported_comment = fetch_report_target(obj.target_type, obj.target_id)
            if reported_comment is None:
                return format_html("comment #{}", str(obj.target_id)[:8])
            return format_html(
                '<a href="{}">comment by {}</a>',
                reverse("admin:social_comment_change", args=[reported_comment.pk]),
                reported_comment.author.nickname,
            )
        return str(obj.target_id)[:8]

    @admin.display(description="Reports on this target", ordering="target_id")
    def reports_on_target(self, obj):
        target_pending_reports = _get_pending_reports_for_target(
            obj.target_type, obj.target_id
        )
        total_report_count = target_pending_reports.count()
        distinct_reporter_count = (
            target_pending_reports.values("reporter").distinct().count()
        )
        auto_flagged_count = target_pending_reports.filter(auto_flagged=True).count()
        user_report_count = total_report_count - auto_flagged_count
        return (
            f"User reports: {user_report_count}. "
            f"Auto: {auto_flagged_count}. "
            f"Distinct pen names: {distinct_reporter_count}."
        )

    @admin.display(description="What to do")
    def signal_display(self, obj):
        if obj.target_type == Report.TargetType.COMMENT:
            reported_comment = fetch_report_target(obj.target_type, obj.target_id)
            if reported_comment is None:
                return "-"
            if reported_comment.is_hidden:
                return mark_safe(
                    '<span class="signal-danger"><b>Hidden</b> - comment removed from the post. Approve to restore or dismiss to leave hidden.</span>'
                )
            return mark_safe(
                '<span class="signal-success"><b>Visible</b> - comment is live. Choose hide to remove it.</span>'
            )
        if obj.target_type != Report.TargetType.POST:
            return mark_safe('<span class="signal-muted">- not a post</span>')
        reported_post = fetch_report_target(obj.target_type, obj.target_id)
        if reported_post is None:
            return "-"
        if obj.auto_flagged:
            # TODO: Better way to detect content breaking guidelines without censoring words?
            return mark_safe(
                '<span class="signal-warning"><b>Auto-flagged - hidden</b> - censored words detected. Awaiting review. No community threshold needed.</span>'
            )
        if reported_post.visibility == Post.Visibility.PENDING_REVIEW:
            return mark_safe(
                '<span class="signal-danger"><b>Hidden - awaiting review</b> - post is PENDING_REVIEW (hidden from feeds). Review and approve/hide.</span>'
            )
        moderation_settings = ModerationSettings.get_solo()
        pending_report_queryset = _get_pending_reports_for_target(
            Report.TargetType.POST, reported_post.id
        )
        user_report_queryset = pending_report_queryset.filter(auto_flagged=False)
        distinct_user_reporter_count = (
            user_report_queryset.values("reporter").distinct().count()
        )
        total_user_report_count = user_report_queryset.count()
        reading_time_seconds = estimate_reading_time(
            getattr(reported_post, "content", "") or ""
        )
        dwell_needed_seconds = int(
            reading_time_seconds * moderation_settings.dwell_fraction
        )
        interacting_pen_name_ids = set(
            PostView.objects.filter(
                post=reported_post,
                is_noscript=False,
                dwell_seconds__gte=dwell_needed_seconds,
            ).values_list("pen_name_id", flat=True)
        ) | set(
            Follow.objects.filter(following=reported_post.pen_name).values_list(
                "follower_id", flat=True
            )
        )
        interacting_reader_count = len(interacting_pen_name_ids)
        hide_score_ratio = bayesian_ratio(reported_post)
        needed_threshold_percent = f"{moderation_settings.threshold * 100:.0f}%"
        hide_score_percent = f"{hide_score_ratio * 100:.1f}%"
        will_hide_report = (
            hide_score_ratio > moderation_settings.threshold
            and distinct_user_reporter_count >= 3
        )
        signal_class = ("signal-success", "signal-danger")[will_hide_report]
        signal_title = ("Stays visible", "Would hide")[will_hide_report]
        stay_visible_note = (
            f"(needs {needed_threshold_percent} to hide, ≥3 reporters). "
            f"Bayesian {hide_score_percent}."
        )
        would_hide_note = (
            f"({needed_threshold_percent}). Bayesian {hide_score_percent} > "
            f"{needed_threshold_percent} and ≥3 reporters."
        )
        hide_verdict_note = (stay_visible_note, would_hide_note)[will_hide_report]
        return format_html(
            '<span class="{}"><b>{}</b> - {} reports from {} pens / {} readers {}.</span>',
            signal_class,
            signal_title,
            total_user_report_count,
            distinct_user_reporter_count,
            interacting_reader_count,
            hide_verdict_note,
        )

    def _set_reports(
        self,
        request,
        queryset,
        status,
        visibility_action=None,
        notify=False,
        decision="",
        notes="",
    ):
        processed_report_count = 0
        resolved_at = timezone.now()
        decision_labels = dict(Report.ModerationDecision.choices)
        status_labels = dict(Report.Status.choices)
        for report in _get_resolvable_reports(queryset, status):
            report.status = status
            report.solved_at = resolved_at
            report.solved_by = request.user
            report.moderator_decision = decision or report.moderator_decision
            report.moderator_notes = notes or report.moderator_notes
            report.save(
                update_fields=[
                    "status",
                    "solved_at",
                    "solved_by",
                    "moderator_decision",
                    "moderator_notes",
                    "updated_at",
                ]
            )
            if visibility_action:
                apply_report_visibility_action(report, visibility_action)
            target_admin_url = _get_report_target_admin_url(report)
            SecurityLog.objects.create(
                actor=request.user,
                target_user=request.user,
                pen_name=report.reporter,
                action=f"report_{status}",
                reason=report.moderator_notes or report.reason[:200],
                target_url=target_admin_url[:512],
            )
            if notify:
                decision_label = decision_labels.get(
                    report.moderator_decision, ""
                ) or status_labels.get(status, status)
                send_reporter_notification(report, decision_label, request.user)
            processed_report_count += 1
        notification_suffix = ""
        if notify:
            notification_suffix = " + notified reporter(s) via inbox (Moderation Team)"
        self.message_user(
            request,
            f"{processed_report_count} reports {status}{notification_suffix}.",
            level=admin_messages.SUCCESS,
        )

    def _handle_moderate(
        self, request, queryset, status, visibility_action, notify, title
    ):
        if "apply" in request.POST:
            decision = request.POST.get("moderator_decision", "")
            notes = request.POST.get("moderator_notes", "")
            self._set_reports(
                request, queryset, status, visibility_action, notify, decision, notes
            )
            return None
        return render(
            request,
            "admin/moderation/report_moderate.html",
            {
                "reports": queryset.select_related("reporter")[:50],
                "queryset": queryset,
                "total_selected": queryset.count(),
                "opts": self.model._meta,
                "title": title,
                "action": request.POST.get("action"),
                "decision_choices": Report.ModerationDecision.choices,
                "notify": notify,
                "action_checkbox_name": ACTION_CHECKBOX_NAME,
            },
        )

    @admin.action(description="Approve - restore visibility, bump reputation")
    def approve_reports(self, request, queryset):
        return self._handle_moderate(
            request, queryset, Report.Status.SOLVED, "approve", False, "Approve reports"
        )

    @admin.action(description="Hide - keep PENDING_REVIEW, dec reputation")
    def hide_reports(self, request, queryset):
        return self._handle_moderate(
            request, queryset, Report.Status.SOLVED, "hide", False, "Hide reports"
        )

    @admin.action(description="Dismiss - no visibility change")
    def dismiss_reports(self, request, queryset):
        return self._handle_moderate(
            request, queryset, Report.Status.DISMISSED, None, False, "Dismiss reports"
        )

    @admin.action(description="Approve + notify reporter")
    def approve_and_notify(self, request, queryset):
        return self._handle_moderate(
            request,
            queryset,
            Report.Status.SOLVED,
            "approve",
            True,
            "Approve + notify reporter",
        )

    @admin.action(description="Hide + notify reporter")
    def hide_and_notify(self, request, queryset):
        return self._handle_moderate(
            request,
            queryset,
            Report.Status.SOLVED,
            "hide",
            True,
            "Hide + notify reporter",
        )

    @admin.action(description="Dismiss + notify reporter")
    def dismiss_and_notify(self, request, queryset):
        return self._handle_moderate(
            request,
            queryset,
            Report.Status.DISMISSED,
            None,
            True,
            "Dismiss + notify reporter",
        )


@admin.register(HiddenQueue)
class HiddenQueueAdmin(ReportAdmin):
    def get_queryset(self, request):
        pending_report_queryset = (
            super().get_queryset(request).filter(status=Report.Status.PENDING)
        )
        hidden_post_id_set = _get_hidden_post_id_set()
        hidden_comment_id_set = _get_hidden_comment_id_set()
        hide_score_threshold = ModerationSettings.get_solo().threshold
        matching_report_id_list = [
            pending_report.pk
            for pending_report in pending_report_queryset
            if _is_hidden_report(
                pending_report,
                hidden_post_id_set,
                hidden_comment_id_set,
                hide_score_threshold,
            )
        ]
        return super().get_queryset(request).filter(pk__in=matching_report_id_list)


@admin.register(VisibleQueue)
class VisibleQueueAdmin(ReportAdmin):
    def get_queryset(self, request):
        pending_report_queryset = (
            super()
            .get_queryset(request)
            .filter(status=Report.Status.PENDING)
            .filter(auto_flagged=False)
        )
        hidden_post_id_set = _get_hidden_post_id_set()
        hidden_comment_id_set = _get_hidden_comment_id_set()
        hide_score_threshold = ModerationSettings.get_solo().threshold
        matching_report_id_list = [
            pending_report.pk
            for pending_report in pending_report_queryset
            if not _is_hidden_report(
                pending_report,
                hidden_post_id_set,
                hidden_comment_id_set,
                hide_score_threshold,
            )
        ]
        return super().get_queryset(request).filter(pk__in=matching_report_id_list)


@admin.register(ModerationSettings)
class ModerationSettingsAdmin(admin.ModelAdmin):
    list_display = (
        "id",
        "threshold",
        "min_interactions",
        "dwell_fraction",
        "base_censor_threshold",
        "alpha",
        "beta",
        "updated_at",
    )
    fieldsets = (
        (
            None,
            {
                "fields": (
                    "threshold",
                    "min_interactions",
                    "dwell_fraction",
                    "base_censor_threshold",
                ),
                "description": "Core thresholds - instance-specific, change only via superuser. Leaking these still requires ≥3 distinct reporters + enough readers to hide.",
            },
        ),
        (
            "Bayesian smoothing",
            {
                "fields": ("alpha", "beta"),
                "description": "Smoothing prior: score = (reporters + α)/(readers + α + β). Default α=1, β=9 → 10% prior. Higher β = harder to hide small posts.",
            },
        ),
        (
            "Rate limit",
            {
                "fields": ("throttle_report_per_day",),
                "description": "Anti-brigading: max reports per pen per day.",
            },
        ),
    )

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PenNameReputation)
class PenNameReputationAdmin(admin.ModelAdmin):
    list_display = ("pen_name", "score", "updated_at")
    readonly_fields = ("pen_name", "score", "updated_at")

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(PostView)
class PostViewAdmin(admin.ModelAdmin):
    list_display = ("pen_name", "post", "dwell_seconds", "is_noscript", "viewed_at")
    list_filter = ("is_noscript",)
    readonly_fields = ("pen_name", "post", "dwell_seconds", "is_noscript")

    def has_add_permission(self, request):
        return False
