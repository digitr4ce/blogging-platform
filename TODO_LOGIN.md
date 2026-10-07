# TODO: Login Hardening (after reporting is done)

Login currently uses stock `django.contrib.auth` views with no brute-force
protection.

## Decide: django-axes vs django-defender

Per https://tech.marksblogg.com/django-admin-logins.html, do not hand-roll
a lockout view — adopt a maintained package instead:

- `django-axes`: tracks failed attempts (DB-backed), configurable lockout
  after N failures, admin integration showing blocked IPs/users.
- `django-defender`: same idea but Redis-backed (fits our `REDIS_URL`
  prod setup), blocks by IP and username.

We briefly prototyped a custom `RateLimitedLoginView` (5 failures per
username+IP → 15-minute cache lockout) and reverted it in favour of this.
Evaluate both packages against our locmem-dev / Redis-prod cache split
before picking one.

## Migrate to django-allauth

Separately, replace the hand-rolled `register` view and stock auth URLs
with `django-allauth` (registration, email verification, password reset,
optional social login) in the same pass, since it overlaps with axes/
defender integration.
