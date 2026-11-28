# proxy/test_stats.py
"""Run: python3 test_stats.py (plain asserts, prints PASS)."""
import json
import os
import time
from collections import deque

import state
import stats
import version

MB = 1 << 20


def reset():
    state.conns.clear()
    state.closed.clear()
    state.events.clear()


def add(cid, up, down, queue_mb, cap_mb=100, lazy=False, n=10):
    now = time.time()
    c = state.open_conn(cid, "10.0.0.2", f"host{cid}.example", 80, cap_mb * MB)
    c["queue"] = int(queue_mb * MB)
    c["lazy"] = lazy
    c["samples"].extend((now - n + i, up, down, queue_mb) for i in range(n))
    return c


def view(snap, cid):
    return [v for v in snap["conns"] if v["id"] == cid][0]


def verdict_for(**kw):
    reset()
    gaps = kw.pop("gaps", 0)
    add(1, **kw)
    for _ in range(gaps):
        state.event(1, "GAP", "silent")
    s = stats.snapshot()
    return s["verdict"]["state"], view(s, 1)["state"]


# every state is reachable
assert verdict_for(up=8, down=8, queue_mb=100) == ("ok", "ok")  # 100 MB at 1 MB/s = 100 s
assert verdict_for(up=8, down=8, queue_mb=10) == ("buffer_low", "buffer_low")  # 10 s
assert verdict_for(up=8, down=8, queue_mb=2, gaps=1) == ("upstream", "upstream")  # gap
assert verdict_for(up=8, down=8, queue_mb=2) == ("upstream", "upstream")  # up <= 1.1 * down
assert verdict_for(up=20, down=8, queue_mb=2)[1] == "buffer_low"  # fast upstream, no gaps
assert verdict_for(up=20, down=4, queue_mb=95) == ("client", "client")
assert verdict_for(up=8, down=0.1, queue_mb=5) == ("no_playback", "idle")
assert verdict_for(up=8, down=0.1, queue_mb=5, lazy=True) == ("no_playback", "lazy")
reset()
assert stats.snapshot()["verdict"]["state"] == "no_playback"

# old gaps (older than 60 s) do not count
reset()
add(1, up=20, down=8, queue_mb=2)
state.events.append({"t": time.time() - 120, "id": 1, "kind": "GAP", "text": ""})
assert stats.snapshot()["verdict"]["state"] == "buffer_low"

# overall verdict is the worst state
reset()
add(1, up=8, down=8, queue_mb=100)
add(2, up=8, down=8, queue_mb=2)
assert stats.snapshot()["verdict"]["state"] == "upstream"

# buffer_s math: 8 MB queued at 16 Mbit/s (2 MB/s) -> ~4.2 s (MB is 2**20, Mbit is 1e6)
reset()
add(1, up=20, down=16, queue_mb=8)
v = view(stats.snapshot(), 1)
assert abs(v["buffer_s"] - 8 * MB / 2e6) < 0.1, v["buffer_s"]
assert v["fill_pct"] == 8.0 and v["queue_mb"] == 8.0 and len(v["samples"]) == 10
reset()
add(1, up=1, down=0.4, queue_mb=8)
assert view(stats.snapshot(), 1)["buffer_s"] is None

# averaging uses the last 5 samples, sparkline the last 120
reset()
c = add(1, up=0, down=0, queue_mb=1, n=0)
now = time.time()
c["samples"].extend((now - 200 + i, 1.0 if i < 195 else 11.0, 1.0, 1) for i in range(200))
v = view(stats.snapshot(), 1)
assert v["up_mbit"] == 11.0 and len(v["samples"]) == 120

# wasted_mb and short count (closed only)
reset()
add(1, up=1, down=1, queue_mb=0)
state.conns[1]["up"] = 50 * MB
state.conns[1]["down"] = 10 * MB
add(2, up=1, down=1, queue_mb=0)
state.conns[2]["up"] = 30 * MB
state.conns[2]["down"] = 0
state.close_conn(2)
state.closed[-1]["t1"] = state.closed[-1]["t0"] + 1.0  # shorter than 3 s
add(3, up=1, down=1, queue_mb=0)
state.close_conn(3)
state.closed[-1]["t1"] = state.closed[-1]["t0"] + 60.0
s = stats.snapshot()
assert s["totals"]["wasted_mb"] == 30.0, s["totals"]
assert s["totals"]["short_closed"] == 1
assert s["totals"]["read_mb"] == 80.0 and s["totals"]["delivered_mb"] == 10.0
assert [r["id"] for r in s["recent"]] == [3, 2] and s["recent"][1]["short"] is True

# lists are capped and events are newest first
reset()
for i in range(50):
    state.event(i, "GAP")
    state.closed.append(dict(state.open_conn(1000 + i, "c", "h", 1, 1), t1=time.time()))
s = stats.snapshot()
assert len(s["events"]) == 40 and s["events"][0]["t"] >= s["events"][-1]["t"]
assert len(s["recent"]) == 20

# default language is English and the snapshot reports it
reset()
snap = stats.snapshot()
assert snap["lang"] == "en" and snap["verdict"]["text"] == stats.TEXT_EN["no_playback"]

# the snapshot reports the version; the env overrides the file constant
os.environ.pop("KODI_HILFER_VERSION", None)
assert stats.snapshot()["version"] == version.__version__
os.environ["KODI_HILFER_VERSION"] = "20261128.99"
assert stats.snapshot()["version"] == "20261128.99"
os.environ["KODI_HILFER_VERSION"] = ""
assert stats.snapshot()["version"] == version.__version__
os.environ.pop("KODI_HILFER_VERSION")

# routes and serialisation
reset()
add(1, up=8, down=8, queue_mb=10)
state.closed.append({**state.conns[1], "t1": time.time(), "samples": deque()})
code, ctype, body = stats.handle("/stats.json")
assert code == 200 and ctype.startswith("application/json")
assert json.loads(body)["conns"][0]["id"] == 1
json.dumps(stats.snapshot())
for p in ("/stats", "/"):
    code, ctype, body = stats.handle(p)
    assert code == 200 and ctype.startswith("text/html") and b"stats.json" in body
assert stats.handle("/stats?x=1")[0] == 200
assert stats.handle("/nope")[0] == 404
assert stats.handle("/stats.json/x")[0] == 404

# the tunnel status (including its kind) is passed through unchanged
class FakeTunnel:
    def status(self):
        return {"kind": "tls", "host": "tls.example.com", "connected": True, "since": 1.0, "restarts": 0, "last_error": ""}

reset()
state.tunnel = FakeTunnel()
assert stats.snapshot()["tunnel"] == FakeTunnel().status()
state.tunnel = None
assert stats.snapshot()["tunnel"] is None
print("PASS")
