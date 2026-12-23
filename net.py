"""Faster internet lookups for Chad. Imported once, at the top of chad.py.

Every request (Gemini, Edge's voice) starts by asking the router for the
server's address. Some home routers answer the IPv6 half of that question
slowly or not at all, which costs about 5 seconds per request. So Chad:

  1. asks for IPv4 addresses only (FORCE_IPV4=true), and
  2. remembers each answer for a few minutes, so repeat requests skip the
     lookup entirely.

Set FORCE_IPV4=false in .env to turn the IPv4-only part off.
"""

import os
import socket
import threading
import time

FORCE_IPV4 = os.getenv("FORCE_IPV4", "true").lower() == "true"
CACHE_SECONDS = 300

_real_getaddrinfo = socket.getaddrinfo
_cache = {}
_lock = threading.Lock()


def _getaddrinfo(host, port, family=0, type=0, proto=0, flags=0):
    if FORCE_IPV4 and family == socket.AF_UNSPEC:
        family = socket.AF_INET
    key = (host, port, family, type, proto, flags)
    with _lock:
        hit = _cache.get(key)
        if hit and time.monotonic() - hit[0] < CACHE_SECONDS:
            return hit[1]
    result = _real_getaddrinfo(host, port, family, type, proto, flags)
    with _lock:
        _cache[key] = (time.monotonic(), result)
    return result


socket.getaddrinfo = _getaddrinfo
