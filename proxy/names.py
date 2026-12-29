# proxy/names.py
"""File names for the stats page. HTTPS is a CONNECT tunnel, so its URL is invisible: the name from a
plain http request that was answered with a redirect is remembered for the target's domain and
reused for a later CONNECT of the same client. Only the name is kept, other query parameters are
secrets (tokens, signatures).
"""
import re
import unicodedata
from urllib.parse import parse_qs, unquote, urlsplit

MEDIA = (".mkv", ".mp4", ".avi", ".ts", ".m4v", ".mov", ".wmv", ".mpg", ".mpeg", ".iso", ".m2ts", ".webm", ".m3u8")
MAX_LEN = 150
_seen = {}   # (client, domain) -> file name; a few entries at most, so no expiry


def file_name(url):
    u = urlsplit(url)
    name = parse_qs(u.query).get("filename", [""])[0]
    if not name:
        name = unquote(u.path.rsplit("/", 1)[-1])
        if not name.lower().endswith(MEDIA):
            return ""
    return "".join(c for c in name if unicodedata.category(c)[0] != "C")[:MAX_LEN]


def _domain(host):
    return ".".join(host.lower().split(".")[-2:])


def remember(client, name, chunk):
    """chunk is the first upstream data of a plain http connection; a redirect hands the name on."""
    status, *headers = chunk.split(b"\r\n\r\n", 1)[0].decode("latin1").split("\r\n")
    if not re.match(r"HTTP/\S+ 3\d\d\b", status):
        return
    for line in headers:
        key, _, value = line.partition(":")
        if key.lower() == "location":
            try:
                host = urlsplit(value.strip()).hostname
            except ValueError:
                return   # a broken Location must not break the transfer
            if host:
                _seen[(client, _domain(host))] = name


def lookup(client, host):
    return _seen.get((client, _domain(host)), "")
