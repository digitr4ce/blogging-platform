from django.db import models
from django_prose_editor.fields import ProseEditorField


class Post(models.Model):
    pen_name = models.ForeignKey(
        'users.PenName',
        on_delete=models.PROTECT,
    )
    is_visible = models.BooleanField(default=True, db_index=True)
    title = models.CharField(max_length=100)
    description = models.CharField(max_length=100)
    content = ProseEditorField(
        extensions={
            "Bold": True,
            "Italic": True,
            "Heading": True,
            "BulletList": True,
            "OrderedList": True,
            "ListItem": True,
            "Link": True,
            "CodeBlock": True,
            "Blockquote": True,
        },
        sanitize=True,
    )

    def __str__(self):
        return self.title
