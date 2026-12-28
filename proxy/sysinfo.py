# proxy/sysinfo.py
"""Process and host load for the stats page. run() samples /proc once a second; view() is the
JSON block `system` of /stats.json. Inside a container started with --network host, /proc/stat,
/proc/meminfo and loadavg show the whole proxy host, /proc/self shows only this proxy.
"""
import asyncio
import os
import time
from collections import deque

TICK = os.sysconf("SC_CLK_TCK")
CORES = os.cpu_count() or 1
SPARK = 120
history = deque(maxlen=300)   # dicts, one per second, same keys as view()["now"]
MB = 1 << 20


def _proc_ticks():
    with open("/proc/self/stat") as f:
        p = f.read().rsplit(")", 1)[1].split()   # name may contain spaces, so split after ')'
    return int(p[11]) + int(p[12])               # utime + stime


def _host_ticks():
    with open("/proc/stat") as f:
        v = [int(x) for x in f.readline().split()[1:9]]
    return sum(v), v[3] + v[4]                   # total, idle + iowait


def _meminfo():
    out = {}
    with open("/proc/meminfo") as f:
        for ln in f:
            k, _, v = ln.partition(":")
            out[k] = int(v.split()[0]) * 1024
    return out


def _rss():
    with open("/proc/self/status") as f:
        for ln in f:
            if ln.startswith("VmRSS:"):
                return int(ln.split()[1]) * 1024
    return 0


def _count(path):
    try:
        return len(os.listdir(path))
    except OSError:
        return 0


def take(prev, qdir):
    """One sample. prev = (t, proc_ticks, host_total, host_idle) of the previous call or None."""
    t, pt, (ht, hi) = time.time(), _proc_ticks(), _host_ticks()
    mem, load = _meminfo(), os.getloadavg()
    proc_cpu = host_cpu = None
    if prev:
        dt = t - prev[0]
        if dt > 0:
            proc_cpu = (pt - prev[1]) / TICK / dt * 100
        if ht > prev[2]:
            host_cpu = (1 - (hi - prev[3]) / (ht - prev[2])) * 100
    try:
        vfs = os.statvfs(qdir)
        free, total = vfs.f_bavail * vfs.f_frsize, vfs.f_blocks * vfs.f_frsize
    except OSError:
        free = total = 0
    used = mem["MemTotal"] - mem.get("MemAvailable", mem["MemFree"])
    rec = {"t": t, "proc_cpu": proc_cpu, "host_cpu": host_cpu, "rss_mb": _rss() / MB,
           "mem_total_mb": mem["MemTotal"] / MB, "mem_avail_mb": mem.get("MemAvailable", 0) / MB,
           "mem_used_pct": used / mem["MemTotal"] * 100, "load1": load[0], "load5": load[1],
           "threads": _count("/proc/self/task"), "fds": _count("/proc/self/fd"),
           "disk_free_gb": free / 1e9, "disk_total_gb": total / 1e9}
    return (t, pt, ht, hi), rec


async def run(qdir="/"):
    prev = None
    while True:
        try:
            prev, rec = take(prev, qdir)
            history.append(rec)
        except (OSError, ValueError, KeyError, IndexError):
            prev = None   # a bad sample must not kill the sampler; the next one starts a fresh delta
        await asyncio.sleep(1)


def view():
    last = history[-1] if history else None
    keys = ("proc_cpu", "host_cpu", "rss_mb", "mem_used_pct")
    spark = {k: [h[k] for h in list(history)[-SPARK:] if h[k] is not None] for k in keys}
    return {"cores": CORES, "now": dict(last) if last else None, "spark": spark}
