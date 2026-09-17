from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.utils import timezone
from social.models import FollowRequest, PostTag, Tag
from users.models import PenName, UserProfile

from blogging_services.models import Post


class Command(BaseCommand):
    help = "Seed demo users, pen names, and posts of all visibility types"

    def handle(self, *args, **options):
        User = get_user_model()
        now = timezone.now()

        seeds = [
            (
                "alice-seed_script",
                "pen-alice-seed",
                "Writes essays on tech & culture",
                PenName.FollowPrivacy.PRIVATE,
            ),
            (
                "bob-seed_script",
                "pen-bob-seed",
                "Longform fiction",
                PenName.FollowPrivacy.PUBLIC,
            ),
            (
                "carol-seed_script",
                "pen-carol-seed",
                "Philosophy & essays",
                PenName.FollowPrivacy.PRIVATE,
            ),
        ]
        pens = {}
        for username, nickname, bio, privacy in seeds:
            user, created = User.objects.get_or_create(username=username)
            if created:
                user.set_password("password123")
                user.save()
                self.stdout.write(f"Created user {username} / password123")
            pen, _ = PenName.objects.update_or_create(
                nickname=nickname,
                defaults={
                    "bio": bio,
                    "follow_privacy": privacy,
                    "status": PenName.Status.ACTIVE,
                },
            )
            pens[nickname] = pen
            profile, _ = UserProfile.objects.get_or_create(user=user)
            profile.pen_name_ids = [str(pen.pk)]
            profile.selected_pen_name_id = str(pen.pk)
            profile.save()
            self.stdout.write(f"  pen {nickname} -> {username} privacy={privacy}")

        post_specs = [
            (
                "pen-alice-seed",
                "RTTD",
                "rttd",
                Post.Visibility.PUBLIC,
                -24,
                "Public demo post - should be world-visible",
                ["essays", "tech", "culture"],
            ),
            (
                "pen-alice-seed",
                "Private Thoughts",
                "private-thoughts",
                Post.Visibility.PRIVATE,
                -12,
                "Private demo post - only via direct preview, 404 to others",
                ["personal", "diary"],
            ),
            (
                "pen-alice-seed",
                "Logged In Essay",
                "logged-in-essay",
                Post.Visibility.LOGGED_IN,
                -6,
                "Logged-in demo post - visible to authenticated",
                ["essays", "community"],
            ),
            (
                "pen-alice-seed",
                "Draft Idea",
                "draft-idea",
                Post.Visibility.PUBLIC,
                None,
                "Draft - published_at None, hidden even as PUBLIC",
                ["draft", "ideas"],
            ),
            (
                "pen-alice-seed",
                "Future Post",
                "future-post",
                Post.Visibility.PUBLIC,
                +48,
                "Future - published_at in 48h, hidden until then",
                ["future", "tech"],
            ),
            (
                "pen-bob-seed",
                "Public Fiction",
                "public-fiction",
                Post.Visibility.PUBLIC,
                -24,
                "Public fiction by pen-bob-seed",
                ["fiction", "storytelling", "cyberpunk"],
            ),
            (
                "pen-bob-seed",
                "Alice For Bob",
                "alice-for-bob",
                Post.Visibility.LOGGED_IN,
                -12,
                "Logged-in post for followers",
                ["fiction", "community", "collab"],
            ),
            (
                "pen-carol-seed",
                "Philosophy Intro",
                "philosophy-intro",
                Post.Visibility.PUBLIC,
                -24,
                "Tag demo: philosophy",
                ["philosophy", "essays", "culture"],
            ),
        ]

        for pen_name, title, slug, visibility, offset_hours, desc, tags in post_specs:
            pen = pens[pen_name]
            published_at = (
                None if offset_hours is None else now + timedelta(hours=offset_hours)
            )
            post, created = Post.objects.update_or_create(
                pen_name=pen,
                slug=slug,
                defaults={
                    "title": title,
                    "description": desc,
                    "content": f"<p>{desc}</p><p>Demo content for <strong>{title}</strong> by {pen.nickname}.</p>",
                    "visibility": visibility,
                    "published_at": published_at,
                },
            )
            self.stdout.write(
                f"  post {pen.nickname}/{slug} ({visibility}, published_at={published_at}) {'created' if created else 'updated'}"
            )
            for tag_name in tags:
                tag, _ = Tag.objects.get_or_create(name=tag_name)
                PostTag.objects.get_or_create(post=post, tag=tag)

        alice_pen = pens["pen-alice-seed"]
        bob_pen = pens["pen-bob-seed"]
        _, created = FollowRequest.objects.get_or_create(
            requester=bob_pen,
            target=alice_pen,
            defaults={
                "status": FollowRequest.Status.PENDING,
                "expires_at": now + timedelta(days=15),
                "attempt_count": 1,
            },
        )
        if created:
            self.stdout.write(
                "  follow request: pen-bob-seed -> pen-alice-seed (pending)"
            )

        self.stdout.write(
            self.style.SUCCESS("Seed done. Log in as alice/bob/carol with password123.")
        )
