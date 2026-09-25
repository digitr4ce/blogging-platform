"""Fair ratelimits dict for all writes — keeps Hetzner CX11 (1 vCPU/2GB) serving 500 MAU."""

# Used as reference for @ratelimit decorators across views.
# Do not import this at runtime for logic, just documentation + central tuning.

RATES = {
    "create_post": "1/s, 20/m, 100/h, 300/d",
    "report": "10/d per pen, 30/d per IP",
    "follow": "30/h, 100/d",
    "message": "10/h, 50/d",
    "beacon": "120/m",
    "admin": "100/m per staff",
}
