# proxy/test_ahead.py
"""Bounded read-ahead: an idle connection must not fill BUF_MB, a steady reader gets about rate x seconds,
a reader that stops falls back to the floor. Unit test of pipe.ahead_limit plus an end to end run
through relay.py. Run: python3 test_ahead.py
"""
import asyncio
import collections
import os
import subprocess
import sys
import time

import pipe

CFG = {"ahead_sec": 120.0, "ahead_min_mb": 16}
MB = 1 << 20


def rec(lazy, mbit_per_s):
    """A connection record whose last 20 one second samples show the client taking `mbit_per_s`."""
    s = collections.deque(maxlen=900)
    for i in range(20):
        s.append((time.time() - 20 + i, 0.0, mbit_per_s, 0.0))
    return {"lazy": lazy, "samples": s}


def unit():
    assert pipe.ahead_limit(rec(True, 50), CFG) == pipe.LAZY_AHEAD, "lazy connections keep the small fixed limit"
    assert pipe.ahead_limit(rec(False, 0), CFG) == 16 * MB, "an idle connection falls back to the floor"
    lim = pipe.ahead_limit(rec(False, 40), CFG)
    assert lim is not None
    want = 40e6 / 8 * 120
    assert abs(lim - want) < 1, (lim, want)                          # 40 Mbit/s x 120 s = 600 MB
    assert pipe.ahead_limit(rec(False, 1), CFG) == 16 * MB, "a trickle stays at the floor"
    assert pipe.ahead_limit(rec(False, 40), {"ahead_sec": 0, "ahead_min_mb": 16}) is None, "0 = no limit"
    burst = collections.deque([(0, 0, 0, 0)] * 14 + [(0, 0, 400.0, 0)], maxlen=900)   # one 400 Mbit/s second
    burst_lim = pipe.ahead_limit({"lazy": False, "samples": burst}, CFG)
    assert burst_lim is not None and burst_lim < 700 * MB, "a single burst must not open the gate"
    print("unit ok")


async def upstream(r, w):
    await r.read(4096)
    w.write(b"HTTP/1.1 200 OK\r\n\r\n")
    try:
        while True:
            w.write(b"x" * 262144)
            await w.drain()
    except OSError:
        return


async def run_case(name, reader, secs, env_extra):
    srv = await asyncio.start_server(upstream, "127.0.0.1", 18095)
    env = dict(os.environ, PORT="13195", BIND="127.0.0.1", ALLOW="127.0.0.1/32", PORTS="18095", QUEUE_MODE="ram",
               BUF_MB="1024", RATE_MBIT="0", LAZY_MB="1", LAZY_SEC="0", STATS="0", SYSINFO="0", LOG_EVERY="0", **env_extra)
    p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await asyncio.sleep(1.2)
    r, w = await asyncio.open_connection("127.0.0.1", 13195)
    w.write(b"CONNECT 127.0.0.1:18095 HTTP/1.1\r\n\r\n")
    await r.readuntil(b"\r\n\r\n")
    w.write(b"GET /f HTTP/1.1\r\n\r\n")
    await r.readuntil(b"\r\n\r\n")
    got, t0 = 0, time.time()
    while time.time() - t0 < secs:
        step = reader(time.time() - t0)
        if step is None:                       # reader stops completely
            await asyncio.sleep(0.2)
            continue
        got += len(await r.read(step[0]))
        await asyncio.sleep(step[1])
    await asyncio.sleep(0.5)
    rss = int(open(f"/proc/{p.pid}/status").read().split("VmRSS:")[1].split()[0]) // 1024
    w.close()
    p.terminate()
    p.wait()
    srv.close()
    print(f"  {name:<38} client took {got / MB:6.1f} MB | relay RSS {rss:4d} MB")
    return got, rss


async def main():
    unit()
    # the client takes ~8 Mbit/s (65536 B every 65 ms) for 25 s, then it is judged by RSS (RSS ~ queue + 25 MB base)
    steady = lambda t: (65536, 0.065)
    stopped = lambda t: (65536, 0.065) if t < 5 else None            # reads 5 s, then stops dead (the #60 case)
    idle = lambda t: None                                            # opened and never read
    _, rss_idle = await run_case("idle connection (floor 16 MB)", idle, 12, {"AHEAD_SEC": "120"})
    _, rss_stop = await run_case("reader that stops after 5 s", stopped, 14, {"AHEAD_SEC": "120"})
    _, rss_steady = await run_case("steady ~8 Mbit/s reader", steady, 25, {"AHEAD_SEC": "120"})
    _, rss_off = await run_case("limit off (AHEAD_SEC=0), idle", idle, 12, {"AHEAD_SEC": "0"})
    assert rss_idle < 90, f"idle connection read too much ahead: RSS {rss_idle} MB"
    assert rss_stop < 140, f"a reader that stopped kept reading ahead: RSS {rss_stop} MB"
    assert rss_steady > rss_idle, "a steady reader should be allowed to read further ahead than an idle one"
    assert rss_off > 600, f"AHEAD_SEC=0 should keep the old unlimited behaviour, got only {rss_off} MB"
    print("PASS")


asyncio.run(main())
