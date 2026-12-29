# proxy/pipe.py
"""One proxied connection: client <-> disk queue <-> upstream, with live stats in state.py.

Lazy start: a Kodi seek opens dozens of short probe connections (headers, index) that read 1-2 MB
and leave. Pre-reading 100+ MB for each one wastes the line and delays the real stream. So the
upstream is read only as fast as the client takes data until the client has taken lazy_mb;
after that read-ahead runs into the disk queue, limited to rate_mbit unless that is 0.
All settings come from the cfg dict made by config.load().
"""
import asyncio
import time

import names
import state
from diskq import CHUNK, HEAD, Budget, DiskQueue

LAZY_AHEAD = 2 << 20  # while lazy, never read more than this beyond what the client took
AHEAD_WINDOW = 15     # seconds of client reading that the read-ahead limit is based on
_BUDGET = None


def budget(cfg):
    """The one RAM allowance shared by all connections (ram mode with RAM_BUDGET_MB), else None."""
    global _BUDGET
    if cfg["queue_mode"] != "ram" or not cfg["ram_budget_mb"]:
        return None
    if _BUDGET is None:
        _BUDGET = Budget(cfg["ram_budget_mb"] << 20)   # created inside the running loop
    return _BUDGET


def log(*a):
    print(time.strftime("%F %T"), *a, flush=True)


def maybe_unlock(rec, cfg):
    """Leave lazy mode once the client took lazy_mb and the connection is older than lazy_sec.
    Both are needed: the kernel send buffer hides how much a client really took, seek probes live <= 2 s."""
    if rec["lazy"] and rec["down"] >= cfg["lazy_mb"] << 20 and time.time() - rec["t0"] >= cfg["lazy_sec"]:
        rec["lazy"] = False


def ahead_limit(rec, cfg):
    """How many bytes may be read from upstream beyond what the client has taken, or None = no limit.
    Lazy: a small fixed amount. Afterwards: what the client really takes (average over the last
    AHEAD_WINDOW s, fixed divisor so a short burst counts little) times ahead_sec, but at least
    ahead_min_mb. An idle or seeking connection therefore stays small instead of filling BUF_MB."""
    if rec["lazy"]:
        return LAZY_AHEAD
    if cfg["ahead_sec"] <= 0:
        return None
    recent = list(rec["samples"])[-AHEAD_WINDOW:]
    rate = sum(s[2] for s in recent) / AHEAD_WINDOW * 1e6 / 8   # bytes/s the client takes
    return max(cfg["ahead_min_mb"] << 20, rate * cfg["ahead_sec"])


async def pipe(cid, cr, cw, ur, uw, tag, rec, cfg):
    # ram mode: the head is as big as the whole queue, so DiskQueue never opens a file
    cap = cfg["buf_mb"] << 20
    q = DiskQueue(cap, cfg["qdir"], head=cap if cfg["queue_mode"] == "ram" else HEAD, budget=budget(cfg))
    rate = cfg["rate_mbit"] * 1e6 / 8  # bytes/s from upstream, 0 = unlimited
    rec["lazy"] = cfg["lazy"]
    rec["cap"] = q.cap

    async def c2u():
        while True:
            d = await cr.read(CHUNK)
            if not d:
                return
            uw.write(d)
            await uw.drain()

    async def u2q():
        loop = asyncio.get_running_loop()
        nxt = 0.0
        try:
            while True:
                while True:
                    lim = ahead_limit(rec, cfg)
                    if lim is None or rec["up"] - rec["down"] < lim:
                        break
                    await asyncio.sleep(0.02)
                    maybe_unlock(rec, cfg)  # a paused client must not keep read-ahead locked
                t = time.monotonic()
                d = await ur.read(CHUNK)
                gap = time.monotonic() - t
                if gap > 1 and rec["up"] > 1 << 20:
                    rec["gaps"] += 1
                    rec["max_gap"] = max(rec["max_gap"], gap)
                    log(tag, f"UPSTREAM GAP {gap:.1f}s queue={q.size() >> 20}MB")
                    # event and log texts are English only; the page translates just its own labels
                    state.event(cid, "GAP", f"{gap:.1f} s, queue {q.size() >> 20} MB")
                if not d:
                    return
                if not rec["up"] and rec.get("name") and rec["scheme"] == "http":
                    names.remember(rec["client"], rec["name"], d)   # before the client sees the redirect
                rec["up"] += len(d)
                await q.put(d)
                if rec["lazy"] or rate <= 0:
                    continue
                now = loop.time()
                nxt = max(nxt, now) + len(d) / rate
                if nxt > now:
                    await asyncio.sleep(nxt - now)
        finally:
            q.finish()

    async def q2c():
        full = False
        while True:
            if q.size() == 0 and full:
                rec["empty"] += 1
                full = False
                log(tag, f"BUFFER EMPTY (client waits on upstream) down={rec['down'] >> 20}MB")
                state.event(cid, "EMPTY", f"Kodi drained the queue after {rec['down'] >> 20} MB")
            d = await q.get()
            if not d:
                return
            if q.size() >= 5 << 20:
                full = True
            cw.write(d)
            await cw.drain()
            rec["down"] += len(d)
            maybe_unlock(rec, cfg)

    async def sampler():
        last = (rec["up"], rec["down"], time.monotonic())
        n = 0
        while True:
            await asyncio.sleep(1)
            now = time.monotonic()
            dt = now - last[2]
            up, down = (rec["up"] - last[0]) * 8 / dt / 1e6, (rec["down"] - last[1]) * 8 / dt / 1e6
            rec["queue"] = q.size()
            rec["samples"].append((time.time(), up, down, q.size() / 1048576))
            last = (rec["up"], rec["down"], now)
            n += 1
            if cfg["log_every"] > 0 and n % cfg["log_every"] == 0 and rec["up"] > 1 << 20:
                log(tag, f"up {up:6.1f} Mbit/s  down {down:6.1f} Mbit/s  queue {q.size() >> 20:4d} MB")

    tasks = [asyncio.ensure_future(f()) for f in (c2u, u2q, q2c, sampler)]
    try:
        await asyncio.wait({tasks[0], tasks[2]}, return_when=asyncio.FIRST_COMPLETED)
    finally:
        for t in tasks:
            t.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        q.close()
        log(tag, f"closed up={rec['up'] >> 20}MB down={rec['down'] >> 20}MB empty_events={rec['empty']} "
                 f"dur={time.time() - rec['t0']:.0f}s")
