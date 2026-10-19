from allauth.socialaccount.adapter import DefaultSocialAccountAdapter


# We do not keep first_name and last_name anywhere, anyways.
class SocialAccountAdapter(DefaultSocialAccountAdapter):
    def populate_user(self, request, sociallogin, data):
        user = super().populate_user(request, sociallogin, data)
        user.first_name = ""
        user.last_name = ""
        return user
