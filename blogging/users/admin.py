from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import MembershipPlan, PenName, User, UserProfile

admin.site.register(User, UserAdmin)
admin.site.register(PenName)
admin.site.register(UserProfile)
admin.site.register(MembershipPlan)
