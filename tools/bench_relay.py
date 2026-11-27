# tools/bench_relay.py
"""Reproducible CPU benchmark of the proxy data path.

A fake upstream sends N MB as fast as it is read; the proxy runs as a subprocess; a client pulls
the data through the proxy. Prints CPU seconds of the proxy process per GB moved and the speed.
Scenarios: "fast" (client reads at full speed, queue stays near empty), "slow" (client reads at a
limited rate so the disk queue fills: write + read of every byte). Run from the repo root:
    python3 tools/bench_relay.py [MB] [qdir]
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import time

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "proxy")
RELAY_PORT, UP_PORT = 13190, 18090


async def upstream(r, w, total):
    await r.read(4096)
    w.write(b"HTTP/1.1 200 OK\r\n\r\n")
    block, sent = b"x" * 65536, 0
    try:
        while sent < total:
            w.write(block)
            sent += len(block)
            await w.drain()
    finally:
        w.close()


def cpu_seconds(pid):
    try:
        with open(f"/proc/{pid}/stat") as f:
            p = f.read().rsplit(")", 1)[1].split()
    except OSError as e:
        raise SystemExit(f"relay process is gone (did it crash?): {e}") from e
    return (int(p[11]) + int(p[12])) / os.sysconf("SC_CLK_TCK")


async def client(total, rate_mbit):
    r, w = await asyncio.open_connection("127.0.0.1", RELAY_PORT)
    w.write(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % UP_PORT)
    await r.readuntil(b"\r\n\r\n")
    w.write(b"GET /f HTTP/1.1\r\n\r\n")
    got, t0 = 0, time.monotonic()
    await r.readuntil(b"\r\n\r\n")
    while got < total:
        d = await r.read(65536)
        if not d:
            break
        got += len(d)
        if rate_mbit:
            ahead = got * 8 / 1e6 / rate_mbit - (time.monotonic() - t0)
            if ahead > 0:
                await asyncio.sleep(ahead)
    w.close()
    return got, time.monotonic() - t0


async def scenario(name, total, rate_mbit, qdir, extra_env):
    srv = await asyncio.start_server(lambda r, w: upstream(r, w, total + (64 << 20)), "127.0.0.1", UP_PORT)
    env = dict(os.environ, PORT=str(RELAY_PORT), BIND="127.0.0.1", ALLOW="127.0.0.1/32", PORTS=str(UP_PORT),
               BUF_MB="512", RATE_MBIT="0", LAZY_MB="1", LAZY_SEC="0", STATS="0", SYSINFO="0", LOG_EVERY="0",
               QDIR=qdir, **extra_env)
    p = subprocess.Popen([sys.executable, "-u", "relay.py"], cwd=ROOT, env=env,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await asyncio.sleep(1.2)
    c0 = cpu_seconds(p.pid)
    spy = None
    if os.environ.get("KH_SPY"):  # path to a py-spy binary: sample the proxy (all threads) during the transfer
        spy = subprocess.Popen(["sudo", "-n", os.environ["KH_SPY"], "record", "-d", "4", "-r", "250", "-t", "-f", "raw",
                                "-o", os.environ.get("KH_SPY_OUT", "/var/tmp/spy") + "-" + name.split()[0] + ".txt",
                                "--pid", str(p.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        await asyncio.sleep(0.6)
    got, secs = await client(total, rate_mbit)
    if spy:
        spy.wait()
    c1 = cpu_seconds(p.pid)
    p.terminate()
    p.wait()
    srv.close()
    gb = got / 1e9
    print(f"  {name:<28} {got / 1e6:6.0f} MB in {secs:5.1f} s = {got * 8 / 1e6 / secs:6.0f} Mbit/s | "
          f"proxy CPU {c1 - c0:5.1f} s = {(c1 - c0) / secs * 100:4.0f} % of a core | {(c1 - c0) / gb:5.2f} CPU-s per GB")
    return (c1 - c0) / gb


async def main():
    mb = int(sys.argv[1]) if len(sys.argv) > 1 else 600
    qdir = sys.argv[2] if len(sys.argv) > 2 else tempfile.gettempdir()
    print(f"python {sys.version.split()[0]}, {mb} MB per scenario, queue dir {qdir}")
    for _ in range(1 if os.environ.get("KH_ONCE") else 2):
        await scenario("fast client (queue empty)", mb << 20, 0, qdir, {})
        await scenario("slow client 100 Mbit/s (fills)", mb << 20, 100, qdir, {})


asyncio.run(main())
