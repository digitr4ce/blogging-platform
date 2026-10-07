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
from django.core.exceptions import ValidationError

from blogging_services.models import Post
from moderation.models import (
    ModerationSettings,
    PenNameReputation,
    PostView,
    Report,
    ReportNotification,
)
from moderation.services import (
    bayesian_ratio,
    estimate_reading_time,
    notify_reporter_via_inbox,
    update_reputation_on_moderation,
)
from social.models import Follow
from users.models import PenName, SecurityLog

logger = logging.getLogger(__name__)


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


@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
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

    def has_module_permission(self, request):
        return request.user.is_active and request.user.is_staff

    def has_view_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_change_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_staff

    def has_delete_permission(self, request, obj=None):
        return request.user.is_active and request.user.is_superuser

    def has_add_permission(self, request):
        return False

    def _log_report_delete(self, request, obj):
        target_link = obj.target_url or ""
        if obj.target_type == Report.TargetType.POST:
            try:
                post = Post.objects.get(id=obj.target_id)
                target_link = reverse(
                    "admin:blogging_services_post_change", args=[post.pk]
                )
            except (Post.DoesNotExist, ValueError, ValidationError):
                target_link = obj.target_url or ""
        elif obj.target_type == Report.TargetType.PEN_NAME:
            try:
                pen_name_obj = PenName.objects.get(id=obj.target_id)
                target_link = reverse(
                    "admin:users_penname_change", args=[pen_name_obj.pk]
                )
            except (PenName.DoesNotExist, ValueError, ValidationError):
                target_link = obj.target_url or ""
        SecurityLog.objects.create(
            actor=request.user,
            target_user=request.user,
            pen_name=obj.reporter,
            action="report_deleted",
            reason=f"Deleted report {obj.pk} ({obj.target_type}:{str(obj.target_id)[:8]}): {obj.reason[:200]}",
            target_url=target_link[:512],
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
            try:
                post = Post.objects.select_related("pen_name").get(id=obj.target_id)
                url = reverse("admin:blogging_services_post_change", args=[post.pk])
                if (
                    post.visibility == Post.Visibility.PENDING_REVIEW
                    or obj.auto_flagged
                ):
                    return format_html(
                        '<a href="{}">{} / {}</a>',
                        url,
                        post.pen_name.nickname,
                        post.title[:40],
                    )
                return format_html(
                    '<a href="{}">{} / {}</a> (view <a href="{}">public</a>)',
                    url,
                    post.pen_name.nickname,
                    post.title[:40],
                    post.get_absolute_url(),
                )
            except (Post.DoesNotExist, ValueError, ValidationError):
                return format_html("post #{}", str(obj.target_id)[:8])
        if obj.target_type == Report.TargetType.PEN_NAME:
            try:
                reported_pen_name = PenName.objects.get(id=obj.target_id)
                return format_html("pen: {}", reported_pen_name.nickname)
            except (PenName.DoesNotExist, ValueError, ValidationError):
                return format_html("pen #{}", str(obj.target_id)[:8])
        if obj.target_type == Report.TargetType.CONVERSATION:
            return format_html("conv #{}", str(obj.target_id)[:8])
        return str(obj.target_id)[:8]

    @admin.display(description="Reports on this target", ordering="target_id")
    def reports_on_target(self, obj):
        target_pending_reports = Report.objects.filter(
            target_type=obj.target_type,
            target_id=str(obj.target_id),
            status=Report.Status.PENDING,
        )
        total_report_count = target_pending_reports.count()
        if total_report_count == 0:
            return "-"
        distinct_reporter_count = (
            target_pending_reports.values("reporter").distinct().count()
        )
        auto_flagged_count = target_pending_reports.filter(auto_flagged=True).count()
        community_count = total_report_count - auto_flagged_count
        if auto_flagged_count and community_count == 0:
            return "Auto-flagged by system — no community reports"
        if auto_flagged_count:
            return f"{community_count} community + {auto_flagged_count} auto (total {total_report_count} from {distinct_reporter_count} pen(s))"
        if distinct_reporter_count == 1 and total_report_count == 1:
            return "1 report from 1 pen — no dedup yet"
        return f"{total_report_count} submissions from {distinct_reporter_count} pen(s) on this {obj.target_type}"

    @admin.display(description="What to do")
    def signal_display(self, obj):
        if obj.target_type != Report.TargetType.POST:
            return mark_safe('<span class="signal-muted">— not a post</span>')
        try:
            post = Post.objects.get(id=obj.target_id)
        except (Post.DoesNotExist, ValueError, ValidationError):
            return "-"
        if obj.auto_flagged:
            return mark_safe(
                '<span class="signal-warning"><b>Auto-flagged — hidden</b> — censored words detected. Awaiting review. No community threshold needed.</span>'
            )
        if post.visibility == Post.Visibility.PENDING_REVIEW:
            return mark_safe(
                '<span class="signal-danger"><b>Hidden — awaiting review</b> — post is PENDING_REVIEW (hidden from feeds). Review and approve/hide.</span>'
            )
        moderation_settings = ModerationSettings.get_solo()
        pending_reports = Report.objects.filter(
            target_type=Report.TargetType.POST,
            target_id=str(post.id),
            status=Report.Status.PENDING,
        )
        # exclude auto-flagged from community count for clarity
        community_reports = pending_reports.filter(auto_flagged=False)
        distinct = community_reports.values("reporter").distinct().count()
        total = community_reports.count()
        if total == 0:
            return mark_safe(
                '<span class="signal-success"><b>Stays visible</b> — no community reports (only system auto-flag if any). Awaiting community signal.</span>'
            )
        reading_time_seconds = estimate_reading_time(getattr(post, "content", "") or "")
        dwell_needed_seconds = int(
            reading_time_seconds * moderation_settings.dwell_fraction
        )
        interacting_pen_ids = set(
            PostView.objects.filter(
                post=post, is_noscript=False, dwell_seconds__gte=dwell_needed_seconds
            ).values_list("pen_name_id", flat=True)
        ) | set(
            Follow.objects.filter(following=post.pen_name).values_list(
                "follower_id", flat=True
            )
        )
        interacting_reader_count = len(interacting_pen_ids)
        if interacting_reader_count < moderation_settings.min_interactions:
            return format_html(
                '<span class="signal-muted">Needs {} readers (now {}) — {} report(s) from {} pen(s). <b>Stays visible</b> — not enough signal yet.</span>',
                moderation_settings.min_interactions,
                interacting_reader_count,
                total,
                distinct,
            )
        hide_ratio = bayesian_ratio(post)
        needed_percent = f"{moderation_settings.threshold * 100:.0f}%"
        hide_ratio_percent = f"{hide_ratio * 100:.1f}%"
        if hide_ratio > moderation_settings.threshold and distinct >= 3:
            return format_html(
                '<span class="signal-danger"><b>Would hide</b> — {} reports from {} pens / {} readers ({}). Bayesian {} &gt; {} and ≥3 reporters.</span>',
                total,
                distinct,
                interacting_reader_count,
                needed_percent,
                hide_ratio_percent,
                needed_percent,
            )
        return format_html(
            '<span class="signal-success"><b>Stays visible</b> — {} reports from {} pens / {} readers (needs {} to hide, ≥3 reporters). Bayesian {}.</span>',
            total,
            distinct,
            interacting_reader_count,
            needed_percent,
            hide_ratio_percent,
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
        count = 0
        resolved_at = timezone.now()
        decision_labels = dict(Report.ModerationDecision.choices)
        status_labels = dict(Report.Status.choices)
        for report in queryset.select_related("reporter"):
            if (
                report.status != Report.Status.PENDING
                and status != Report.Status.DISMISSED
            ):
                continue
            report.status = status
            report.solved_at = resolved_at
            report.solved_by = request.user
            if decision:
                report.moderator_decision = decision
            if notes is not None:
                # append or set notes; keep existing if new empty
                if notes:
                    report.moderator_notes = notes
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
            if report.target_type == Report.TargetType.POST:
                try:
                    moderated_post = Post.objects.get(id=report.target_id)
                except (Post.DoesNotExist, ValueError, ValidationError):
                    moderated_post = None
                if moderated_post:
                    if visibility_action == "approve":
                        moderated_post.visibility = Post.Visibility.PUBLIC
                        moderated_post.save(update_fields=["visibility"])
                        update_reputation_on_moderation(
                            moderated_post.pen_name, approved=True
                        )
                    elif visibility_action == "hide":
                        moderated_post.visibility = Post.Visibility.PENDING_REVIEW
                        moderated_post.save(update_fields=["visibility"])
                        update_reputation_on_moderation(
                            moderated_post.pen_name, approved=False
                        )
            # Build link to target for audit
            target_link = report.target_url or ""
            if report.target_type == Report.TargetType.POST:
                try:
                    linked_post = Post.objects.get(id=report.target_id)
                    target_link = reverse(
                        "admin:blogging_services_post_change", args=[linked_post.pk]
                    )
                except (Post.DoesNotExist, ValueError, ValidationError):
                    target_link = report.target_url
            elif report.target_type == Report.TargetType.PEN_NAME:
                try:
                    linked_pen_name = PenName.objects.get(id=report.target_id)
                    target_link = reverse(
                        "admin:users_penname_change", args=[linked_pen_name.pk]
                    )
                except (PenName.DoesNotExist, ValueError, ValidationError):
                    target_link = report.target_url
            SecurityLog.objects.create(
                actor=request.user,
                target_user=request.user,
                pen_name=report.reporter,
                action=f"report_{status}",
                reason=report.moderator_notes or report.reason[:200],
                target_url=target_link[:512],
            )
            if notify:
                decision_label = decision_labels.get(
                    report.moderator_decision, ""
                ) or status_labels.get(status, status)
                try:
                    ReportNotification.objects.create(
                        pen_name=report.reporter,
                        report=report,
                        result=status,
                        notes=report.moderator_notes[:500],
                        solved_by=request.user,
                    )
                except Exception:
                    logger.exception(
                        "Failed to create ReportNotification for report %s",
                        report.pk,
                    )
                try:
                    notify_reporter_via_inbox(
                        report, decision_label, report.moderator_notes, request.user
                    )
                except Exception:
                    logger.exception(
                        "Failed to send inbox notification for report %s",
                        report.pk,
                    )
            count += 1
        suffix = ""
        if notify:
            suffix = " + notified reporter(s) via inbox (Moderation Team)"
        self.message_user(
            request, f"{count} reports {status}{suffix}.", level=admin_messages.SUCCESS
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
        # show intermediate form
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

    @admin.action(description="Approve — restore visibility, bump reputation")
    def approve_reports(self, request, queryset):
        return self._handle_moderate(
            request, queryset, Report.Status.SOLVED, "approve", False, "Approve reports"
        )

    @admin.action(description="Hide — keep PENDING_REVIEW, dec reputation")
    def hide_reports(self, request, queryset):
        return self._handle_moderate(
            request, queryset, Report.Status.SOLVED, "hide", False, "Hide reports"
        )

    @admin.action(description="Dismiss — no visibility change")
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


# Proxy models for two queue views (admin only V1)
class HiddenQueue(Report):
    class Meta:
        proxy = True
        verbose_name = "Hidden / Pending Review"
        verbose_name_plural = "Hidden / Pending Review"


class VisibleQueue(Report):
    class Meta:
        proxy = True
        verbose_name = "Reported / Visible"
        verbose_name_plural = "Reported / Visible"


@admin.register(HiddenQueue)
class HiddenQueueAdmin(ReportAdmin):
    def get_queryset(self, request):
        pending_reports = (
            super().get_queryset(request).filter(status=Report.Status.PENDING)
        )
        hidden_post_ids = set(
            str(post_id)
            for post_id in Post.objects.filter(
                visibility=Post.Visibility.PENDING_REVIEW
            ).values_list("id", flat=True)
        )
        hide_threshold = ModerationSettings.get_solo().threshold
        matching_report_ids = []
        for report in pending_reports:
            if report.auto_flagged or (
                report.target_type == Report.TargetType.POST
                and str(report.target_id) in hidden_post_ids
            ):
                matching_report_ids.append(report.pk)
            else:
                if report.target_type == Report.TargetType.POST:
                    try:
                        queued_post = Post.objects.get(id=report.target_id)
                        if bayesian_ratio(queued_post) > hide_threshold:
                            matching_report_ids.append(report.pk)
                    except (Post.DoesNotExist, ValueError, ValidationError):
                        logger.debug(
                            "Skipping hidden-queue report %s with missing post %s",
                            report.pk,
                            report.target_id,
                        )
        return super().get_queryset(request).filter(pk__in=matching_report_ids)


@admin.register(VisibleQueue)
class VisibleQueueAdmin(ReportAdmin):
    def get_queryset(self, request):
        base_reports = (
            super()
            .get_queryset(request)
            .filter(status=Report.Status.PENDING)
            .filter(auto_flagged=False)
        )
        hidden_post_ids = set(
            str(post_id)
            for post_id in Post.objects.filter(
                visibility=Post.Visibility.PENDING_REVIEW
            ).values_list("id", flat=True)
        )
        hide_threshold = ModerationSettings.get_solo().threshold
        matching_report_ids = []
        for report in base_reports:
            if (
                report.target_type == Report.TargetType.POST
                and str(report.target_id) in hidden_post_ids
            ):
                continue
            if report.target_type == Report.TargetType.POST:
                try:
                    queued_post = Post.objects.get(id=report.target_id)
                    if bayesian_ratio(queued_post) > hide_threshold:
                        continue
                except (Post.DoesNotExist, ValueError, ValidationError):
                    logger.debug(
                        "Keeping visible-queue report %s with missing post %s",
                        report.pk,
                        report.target_id,
                    )
            matching_report_ids.append(report.pk)
        return super().get_queryset(request).filter(pk__in=matching_report_ids)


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
                "description": "Core thresholds — instance-specific, change only via superuser. Leaking these still requires ≥3 distinct reporters + enough readers to hide.",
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
