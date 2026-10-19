from unittest.mock import patch

from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from blogging_services.models import Post
from social.models import Comment
from users.models import PenName

from .models import Report
from .services import apply_report_visibility_action, describe_report_target


def make_user_with_pen(username, nickname):
    user = get_user_model().objects.create_user(
        username=username, password="password123"
    )
    pen_name = PenName.objects.create(nickname=nickname)
    profile = user.profile
    profile.pen_name_ids = [str(pen_name.pk)]
    profile.selected_pen_name_id = str(pen_name.pk)
    profile.save()
    return user, pen_name


class CommentModerationTests(TestCase):
    def setUp(self):
        self.reporter_user, self.reporter_pen_name = make_user_with_pen(
            "reporter", "pen-reporter"
        )
        self.author_user, self.author_pen_name = make_user_with_pen(
            "commenter", "pen-commenter"
        )
        self.post = Post.objects.create(
            pen_name=self.author_pen_name,
            title="Post",
            description="Description",
            content="<p>Content</p>",
            visibility=Post.Visibility.PUBLIC,
            published_at=timezone.now(),
        )
        self.comment = Comment.objects.create(
            post=self.post,
            author=self.author_pen_name,
            body="A reported comment",
        )

    def test_comment_can_be_reported(self):
        self.client.force_login(self.reporter_user)

        response = self.client.post(
            reverse(
                "moderation:report_target",
                kwargs={
                    "target_type": Report.TargetType.COMMENT,
                    "target_id": str(self.comment.id),
                },
            ),
            {"reason": "This breaks the rules"},
        )

        self.assertEqual(response.status_code, 302)
        report = Report.objects.get(
            target_type=Report.TargetType.COMMENT,
            target_id=str(self.comment.id),
        )
        self.assertEqual(report.reporter, self.reporter_pen_name)
        self.assertEqual(report.target_url, self.comment.get_absolute_url())

    def test_hide_and_approve_actions_toggle_comment_visibility(self):
        report = Report.objects.create(
            reporter=self.reporter_pen_name,
            target_type=Report.TargetType.COMMENT,
            target_id=str(self.comment.id),
            reason="Reported",
            status=Report.Status.PENDING,
        )

        apply_report_visibility_action(report, "hide")
        self.comment.refresh_from_db()
        self.assertTrue(self.comment.is_hidden)

        apply_report_visibility_action(report, "approve")
        self.comment.refresh_from_db()
        self.assertFalse(self.comment.is_hidden)

    @patch("moderation.services.should_auto_queue", return_value=True)
    def test_comment_creation_is_auto_screened(self, _should_auto_queue):
        self.client.force_login(self.reporter_user)

        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "Screened comment", "identity": str(self.reporter_pen_name.pk)},
        )

        self.assertEqual(response.status_code, 302)
        comment = Comment.objects.get(body="Screened comment")
        self.assertTrue(comment.is_hidden)
        report = Report.objects.get(
            target_type=Report.TargetType.COMMENT,
            target_id=str(comment.id),
            auto_flagged=True,
        )
        self.assertEqual(report.reporter, self.reporter_pen_name)
        self.assertEqual(report.status, Report.Status.PENDING)

    def test_describe_report_target_includes_comment_context(self):
        report = Report.objects.create(
            reporter=self.reporter_pen_name,
            target_type=Report.TargetType.COMMENT,
            target_id=str(self.comment.id),
            reason="Reported",
            status=Report.Status.PENDING,
        )

        description = describe_report_target(report)

        self.assertIn("comment by pen-commenter", description)
        self.assertIn('"Post"', description)
