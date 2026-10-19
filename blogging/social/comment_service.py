from blogging_platform.utils import get_active_pen_name
from django.core.exceptions import ValidationError
from django.core.paginator import Paginator
from social.models import Comment, blocked_ids_for_pen_name

from .forms import CommentForm

COMMENTS_PER_PAGE = 20


def user_owns_comment(comment, user):
    return bool(
        user
        and user.is_authenticated
        and comment.owner_user_id
        and comment.owner_user_id == str(user.pk)
    )


def get_comment_page_number(comment, user):
    thread_root = comment.thread_root or comment
    actor_pen_name = get_active_pen_name(user)
    root_queryset = Comment.objects.filter(
        post_id=comment.post_id,
        parent__isnull=True,
    )
    if actor_pen_name:
        root_queryset = root_queryset.exclude(
            author_id__in=blocked_ids_for_pen_name(actor_pen_name)
        )
    position = root_queryset.filter(created_at__lte=thread_root.created_at).count()
    return max(1, -(-position // COMMENTS_PER_PAGE))


def build_comment_section_context(request, post, bound_form=None):
    actor_pen_name = get_active_pen_name(request.user)
    blocked_pen_ids = (
        blocked_ids_for_pen_name(actor_pen_name) if actor_pen_name else set()
    )
    root_queryset = (
        Comment.objects.filter(post=post, parent__isnull=True)
        .select_related("author")
        .order_by("created_at")
    )
    if blocked_pen_ids:
        root_queryset = root_queryset.exclude(author_id__in=blocked_pen_ids)
    paginator = Paginator(root_queryset, COMMENTS_PER_PAGE)
    page_obj = paginator.get_page(request.GET.get("comment_page"))
    root_comments = list(page_obj.object_list)
    root_ids = [comment.pk for comment in root_comments]

    descendants = []
    if root_ids:
        descendant_queryset = (
            Comment.objects.filter(post=post, thread_root_id__in=root_ids)
            .select_related("author")
            .order_by("created_at")
        )
        if blocked_pen_ids:
            descendant_queryset = descendant_queryset.exclude(
                author_id__in=blocked_pen_ids
            )
        descendants = list(descendant_queryset)

    comments_by_id = {}
    for comment in root_comments + descendants:
        comment.children = []
        comment.can_delete = user_owns_comment(comment, request.user)
        comments_by_id[comment.pk] = comment
    for comment in comments_by_id.values():
        if comment.parent_id and comment.parent_id in comments_by_id:
            comments_by_id[comment.parent_id].children.append(comment)

    visible_comment_count = Comment.objects.filter(
        post=post,
        is_deleted=False,
        is_hidden=False,
    )
    if blocked_pen_ids:
        visible_comment_count = visible_comment_count.exclude(
            author_id__in=blocked_pen_ids
        )

    form = bound_form or CommentForm(user=request.user)
    if not form.pen_names:
        form = None
    reply_to_id = None
    if form:
        reply_to_id = (
            form.data.get("parent") if form.is_bound else request.GET.get("reply_to")
        )
    reply_target = None
    if reply_to_id:
        reply_target = (
            Comment.objects.filter(
                pk=reply_to_id,
                post=post,
                is_deleted=False,
                is_hidden=False,
            )
            .select_related("author")
            .first()
        )
        if reply_target and form and not form.is_bound:
            form.initial["parent"] = reply_target.pk

    return {
        "comments": root_comments,
        "comment_count": visible_comment_count.count(),
        "comment_page_obj": page_obj,
        "comment_form": form,
        "comment_reply_target": reply_target,
    }


def create_comment(post, user, form):
    parent = None
    parent_id = form.cleaned_data.get("parent")
    if parent_id:
        parent = Comment.objects.filter(pk=parent_id, post=post).first()
        if parent is None or parent.is_deleted or parent.is_hidden:
            raise ValidationError("That comment cannot be replied to.")

    identity = form.cleaned_data["identity"]
    pen_names = {str(pen_name.pk): pen_name for pen_name in form.pen_names}
    author = pen_names[identity]

    comment = Comment(
        post=post,
        author=author,
        parent=parent,
        body=form.cleaned_data["body"],
        owner_user_id=str(user.pk),
    )
    comment.save()
    return comment


def soft_delete_comment(comment):
    comment.body = ""
    comment.is_deleted = True
    comment.save(update_fields=["body", "is_deleted"])
