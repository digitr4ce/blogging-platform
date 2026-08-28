from django.contrib.auth.models import AbstractUser
from django.db import models


class User(AbstractUser):
    selected_pen_name = models.ForeignKey(
        'users.PenName',
        null=True,
        blank=True,
        on_delete=models.SET_NULL,
        related_name='+',
    )


class PenName(models.Model):
    user = models.ForeignKey(
        'users.User',
        on_delete=models.CASCADE,
        related_name='pen_names',
    )
    nickname = models.CharField(max_length=255, unique=True)

    def __str__(self):
        return self.nickname
