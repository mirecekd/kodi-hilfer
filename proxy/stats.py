# proxy/stats.py
"""Live stats: pure functions over state.py. handle(path) -> (status, content_type, body)."""
import json
import os
import time
from urllib.parse import parse_qs

import state
import sysinfo
import version

MB = 1 << 20
PLAY_MBIT = 0.5          # down rate at or above this means the client is really playing
BUFFER_OK_S = 30         # buffer_s >= this: ok
BUFFER_LOW_S = 5         # buffer_s below this: upstream problem
UPSTREAM_RATIO = 1.1     # up <= ratio * down: upstream barely keeps up
GAP_WINDOW_S = 60        # gaps newer than this count against upstream
CLIENT_FILL_PCT = 90     # queue this full and the client slow: client problem
CLIENT_SLOW_RATIO = 0.5  # down < ratio * up: client reads slowly
SHORT_CONN_S = 3         # closed connections shorter than this are suspicious
AVG_SAMPLES = 5
SPARK_SAMPLES = 120
RECENT_COUNT = 20
EVENT_COUNT = 40

# Overall verdict picks the highest rank among played connections.
RANK = {"ok": 0, "client": 1, "buffer_low": 2, "upstream": 3}
TEXT_EN = {
    "ok": "All good, the buffer is sufficient.",
    "buffer_low": "The buffer is shrinking, keep an eye on the source.",
    "upstream": "The source or the path to it cannot keep up: data arrives slower than it is played.",
    "client": "Kodi reads slowly and the queue is full; the network is not the cause.",
    "idle": "The connection is open but nobody is reading.",
    "lazy": "Waiting for Kodi to start reading.",
    "no_playback": "Nothing is playing right now.",
}
TEXT_CS = {
    "ok": "V pořádku, buffer je dostatečný.",
    "buffer_low": "Buffer se ztenčuje, sledujte zdroj.",
    "upstream": "Problém je na straně zdroje nebo cesty Starlink/SOCKS: data nestačí.",
    "client": "Kodi čte pomalu, fronta je plná; síť to není.",
    "idle": "Spojení je otevřené, ale nikdo nečte.",
    "lazy": "Čeká se na začátek čtení z Kodi.",
    "no_playback": "Nic se právě nepřehrává.",
}
TEXTS = {"en": TEXT_EN, "cs": TEXT_CS}
_lang = "en"


def set_lang(lang):
    """Choose the language of verdict texts; anything but 'cs' falls back to English."""
    global _lang
    _lang = lang if lang in TEXTS else "en"

_page_cache = {}


def _avg(samples, idx):
    tail = list(samples)[-AVG_SAMPLES:]
    return sum(s[idx] for s in tail) / len(tail) if tail else 0.0


def _recent_gaps(cid, now):
    return sum(1 for e in list(state.events)
               if e["kind"] == "GAP" and e["id"] == cid and now - e["t"] <= GAP_WINDOW_S)


def _classify(c, up, down, buffer_s, fill, now):
    if down < PLAY_MBIT:
        return "lazy" if c["lazy"] else "idle"
    if fill >= CLIENT_FILL_PCT and down < CLIENT_SLOW_RATIO * up:
        return "client"
    if buffer_s >= BUFFER_OK_S:
        return "ok"
    if buffer_s >= BUFFER_LOW_S:
        return "buffer_low"
    if _recent_gaps(c["id"], now) > 0 or up <= UPSTREAM_RATIO * down:
        return "upstream"
    return "buffer_low"


def _conn_view(c, now, lang):
    samples = list(c["samples"])
    up, down = _avg(samples, 1), _avg(samples, 2)
    buffer_s = c["queue"] / (down * 1e6 / 8) if down >= PLAY_MBIT else None
    fill = 100.0 * c["queue"] / c["cap"] if c["cap"] else 0.0
    state_name = _classify(c, up, down, buffer_s, fill, now)
    spark = [list(s) for s in samples[-SPARK_SAMPLES:]]
    since = spark[0][0] if spark else now
    return {
        "id": c["id"], "client": c["client"], "host": c["host"], "age_s": round(now - c["t0"], 1),
        "scheme": c.get("scheme", ""), "name": c.get("name", ""),
        "up_mbit": round(up, 2), "down_mbit": round(down, 2), "queue_mb": round(c["queue"] / MB, 1),
        "fill_pct": round(fill, 1), "buffer_s": None if buffer_s is None else round(buffer_s, 1),
        "gaps": c["gaps"], "max_gap": c["max_gap"], "empty": c["empty"], "lazy": c["lazy"],
        "state": state_name, "text": TEXTS[lang][state_name], "samples": spark, "direct": bool(c.get("direct")),
        "gap_times": [e["t"] for e in list(state.events)
                      if e["kind"] == "GAP" and e["id"] == c["id"] and e["t"] >= since],
    }


def _closed_view(c):
    dur = (c["t1"] or c["t0"]) - c["t0"]
    return {"id": c["id"], "client": c["client"], "host": c["host"], "duration_s": round(dur, 1),
            "up_mb": round(c["up"] / MB, 1), "down_mb": round(c["down"] / MB, 1),
            "gaps": c["gaps"], "empty": c["empty"], "short": dur < SHORT_CONN_S}


def snapshot(lang=None):
    """lang overrides the configured language for this one snapshot (page ?lang=)."""
    lang = lang if lang in TEXTS else _lang
    now = time.time()
    open_conns = [_conn_view(c, now, lang) for c in list(state.conns.values())]
    closed = list(state.closed)
    recent = [_closed_view(c) for c in closed[-RECENT_COUNT:]][::-1]
    played = [v for v in open_conns if v["state"] in RANK]
    if played:
        worst = max(played, key=lambda v: RANK[v["state"]])["state"]
    else:
        worst = "no_playback"
    totals = {
        "read_mb": round(sum(c["up"] for c in list(state.conns.values()) + closed) / MB, 1),
        "delivered_mb": round(sum(c["down"] for c in list(state.conns.values()) + closed) / MB, 1),
        "wasted_mb": round(sum(c["up"] - c["down"] for c in closed) / MB, 1),
        "short_closed": sum(1 for v in (_closed_view(c) for c in closed) if v["short"]),
        "open": len(open_conns), "closed": len(closed),
    }
    system = sysinfo.view()
    if system["now"]:
        system["now"]["queue_mb_total"] = round(sum(c["queue"] for c in state.conns.values()) / MB, 1)
    return {"now": now, "uptime_s": round(now - state.STARTED, 1), "totals": totals,
            "system": system, "tunnel": state.tunnel.status() if state.tunnel else None,
            "conns": open_conns, "recent": recent,
            "events": list(state.events)[-EVENT_COUNT:][::-1],
            "verdict": {"state": worst, "text": TEXTS[lang][worst]}, "lang": lang,
            "version": version.get_version()}


def _page():
    if "html" not in _page_cache:
        here = os.path.dirname(os.path.abspath(__file__))
        with open(os.path.join(here, "page.html"), "rb") as f:
            _page_cache["html"] = f.read()
    return _page_cache["html"]


def handle(path):
    path, _, query = path.partition("?")
    if path in ("/", "/stats"):
        return 200, "text/html; charset=utf-8", _page()
    if path == "/stats.json":
        return 200, "application/json", json.dumps(snapshot(parse_qs(query).get("lang", [None])[0])).encode("utf-8")
    return 404, "text/plain; charset=utf-8", b"not found\n"
