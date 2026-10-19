from django.contrib.auth import get_user_model
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from blogging_services.models import Post
from users.models import PenName

from .models import Block, Comment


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


def make_post(pen_name, title="A post"):
    return Post.objects.create(
        pen_name=pen_name,
        title=title,
        description="Description",
        content="<p>Content</p>",
        visibility=Post.Visibility.PUBLIC,
        published_at=timezone.now(),
    )


class CommentIdentityTests(TestCase):
    def setUp(self):
        self.user, self.pen_name = make_user_with_pen("author", "pen-author")
        self.post = make_post(self.pen_name)
        self.client.force_login(self.user)

    def test_logged_in_user_can_comment_as_pen_name(self):
        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "A thoughtful comment", "identity": str(self.pen_name.pk)},
        )

        self.assertEqual(response.status_code, 302)
        comment = Comment.objects.get()
        self.assertEqual(comment.author, self.pen_name)
        self.assertEqual(comment.owner_user_id, str(self.user.pk))

    def test_reader_identity_is_not_accepted(self):
        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "Reading along", "identity": "reader"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Comment.objects.exists())

    def test_user_without_pen_name_sees_prompt(self):
        user_without_pen = get_user_model().objects.create_user(
            username="no-pen", password="password123"
        )
        self.client.force_login(user_without_pen)

        response = self.client.get(
            reverse(
                "post_detail",
                kwargs={
                    "pen_name_slug": self.post.pen_name.nickname,
                    "slug": self.post.slug,
                },
            )
        )

        self.assertContains(response, "Create or select a pen name to comment.")
        self.assertNotContains(response, '<textarea name="body"')

    def test_user_without_pen_name_cannot_post(self):
        user_without_pen = get_user_model().objects.create_user(
            username="no-pen-poster", password="password123"
        )
        self.client.force_login(user_without_pen)

        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "No identity", "identity": ""},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("create_pen_name"), response.url)
        self.assertFalse(Comment.objects.exists())

    def test_rejects_another_users_pen_name(self):
        _, other_pen_name = make_user_with_pen("other", "pen-other")

        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "Not mine", "identity": str(other_pen_name.pk)},
        )

        self.assertEqual(response.status_code, 200)
        self.assertFalse(Comment.objects.exists())

    def test_post_detail_renders_comment_form(self):
        response = self.client.get(
            reverse(
                "post_detail",
                kwargs={
                    "pen_name_slug": self.post.pen_name.nickname,
                    "slug": self.post.slug,
                },
            )
        )

        self.assertContains(response, '<textarea name="body"')
        self.assertContains(response, '<select name="identity"')
        self.assertContains(response, "Post comment")

    def test_comment_create_requires_login(self):
        self.client.logout()

        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "Anonymous", "identity": str(self.pen_name.pk)},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse("account_login"), response.url)


class CommentThreadTests(TestCase):
    def setUp(self):
        self.user, self.pen_name = make_user_with_pen("threader", "pen-threader")
        self.post = make_post(self.pen_name)

    def test_deep_replies_keep_their_parent(self):
        parent = Comment.objects.create(
            post=self.post, author=self.pen_name, body="root"
        )
        for _ in range(6):
            child = Comment.objects.create(
                post=self.post, author=self.pen_name, parent=parent, body="reply"
            )
            child.refresh_from_db()
            self.assertEqual(child.parent_id, parent.pk)
            self.assertEqual(child.depth, parent.depth + 1)
            parent = child

        self.assertEqual(parent.depth, 6)

    def test_comments_paginate_oldest_first(self):
        for index in range(21):
            Comment.objects.create(
                post=self.post, author=self.pen_name, body=f"comment {index}"
            )

        self.client.force_login(self.user)
        url = reverse(
            "post_detail",
            kwargs={
                "pen_name_slug": self.post.pen_name.nickname,
                "slug": self.post.slug,
            },
        )

        first_page = self.client.get(url)
        second_page = self.client.get(url, {"comment_page": 2})

        self.assertEqual(len(first_page.context["comments"]), 20)
        self.assertEqual(len(second_page.context["comments"]), 1)

    def test_new_root_comment_redirects_to_its_page(self):
        for index in range(20):
            Comment.objects.create(
                post=self.post, author=self.pen_name, body=f"comment {index}"
            )
        self.client.force_login(self.user)

        response = self.client.post(
            reverse("social:comment_create", args=[self.post.id]),
            {"body": "page two comment", "identity": str(self.pen_name.pk)},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("comment_page=2#comment-", response.url)

    def test_blocked_pen_comments_are_excluded(self):
        _, blocked_pen_name = make_user_with_pen("blocked", "pen-blocked")
        Comment.objects.create(post=self.post, author=blocked_pen_name, body="hidden")

        self.client.force_login(self.user)
        Block.objects.create(blocker=self.pen_name, blocked=blocked_pen_name)
        url = reverse(
            "post_detail",
            kwargs={
                "pen_name_slug": self.post.pen_name.nickname,
                "slug": self.post.slug,
            },
        )

        response = self.client.get(url)

        self.assertEqual(response.context["comments"], [])

    def test_hidden_comment_renders_as_removed(self):
        Comment.objects.create(
            post=self.post, author=self.pen_name, body="spam", is_hidden=True
        )

        self.client.force_login(self.user)
        url = reverse(
            "post_detail",
            kwargs={
                "pen_name_slug": self.post.pen_name.nickname,
                "slug": self.post.slug,
            },
        )

        response = self.client.get(url)

        self.assertEqual(len(response.context["comments"]), 1)
        self.assertContains(response, "This comment is no longer available.")


class CommentDeletionTests(TestCase):
    def setUp(self):
        self.user, self.pen_name = make_user_with_pen("deleter", "pen-deleter")
        self.post = make_post(self.pen_name)

    def test_owner_can_soft_delete_comment(self):
        comment = Comment.objects.create(
            post=self.post,
            author=self.pen_name,
            body="delete me",
            owner_user_id=str(self.user.pk),
        )
        self.client.force_login(self.user)

        response = self.client.post(reverse("social:comment_delete", args=[comment.id]))

        self.assertEqual(response.status_code, 302)
        comment.refresh_from_db()
        self.assertTrue(comment.is_deleted)
        self.assertEqual(comment.body, "")
        self.assertEqual(comment.author, self.pen_name)
        self.assertEqual(comment.owner_user_id, str(self.user.pk))

    def test_non_owner_cannot_delete_comment(self):
        other_user, _ = make_user_with_pen("intruder", "pen-intruder")
        comment = Comment.objects.create(
            post=self.post,
            author=self.pen_name,
            body="mine",
            owner_user_id=str(other_user.pk),
        )

        self.client.force_login(self.user)
        response = self.client.post(reverse("social:comment_delete", args=[comment.id]))

        self.assertEqual(response.status_code, 403)
        comment.refresh_from_db()
        self.assertFalse(comment.is_deleted)
