# proxy/route.py
"""Which hosts skip the upstream (SOCKS or tunnel) and connect straight from this machine.

Needed when a service refuses the address of the cloud box (for example an API that answers 429 to
datacentre ranges) while its download servers are fine, or fast, through the upstream.
Patterns are host names, matched case-insensitively and without a trailing dot:
  api.example.com      exactly this host
  *.example.com        any sub-domain of example.com (not example.com itself)
  .example.com         example.com and any sub-domain
HTTPS arrives as CONNECT, so the proxy only ever sees the host name; the decision is per host name.
"""


def parse_patterns(text):
    """'a.com, *.b.com' -> ['a.com', '*.b.com'] (lower case, empties dropped)."""
    return [p.strip().lower().rstrip(".") for p in (text or "").split(",") if p.strip()]


def is_direct(host, patterns):
    h = (host or "").strip().lower().rstrip(".")
    if not h:
        return False
    for p in patterns:
        if p.startswith("*."):
            if h.endswith(p[1:]) and len(h) > len(p) - 1:
                return True
        elif p.startswith("."):
            if h == p[1:] or h.endswith(p):
                return True
        elif h == p:
            return True
    return False
