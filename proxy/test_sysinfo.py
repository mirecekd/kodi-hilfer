# proxy/test_sysinfo.py
"""sysinfo: proc_cpu must react to a busy loop (about 1 core), view() must be JSON-serialisable,
and the sampler must survive a failing sample. Run: python3 test_sysinfo.py
"""
import asyncio
import json
import tempfile
import threading
import time

import sysinfo


def burn(seconds):
    end = time.time() + seconds
    while time.time() < end:
        sum(i * i for i in range(5000))


def boom():
    raise OSError("boom")


async def main():
    assert sysinfo.view()["now"] is None, "view() before the first sample must have now=None"
    json.dumps(sysinfo.view())
    task = asyncio.ensure_future(sysinfo.run(tempfile.gettempdir()))
    await asyncio.sleep(1.5)
    th = threading.Thread(target=burn, args=(4,))
    th.start()
    await asyncio.sleep(4.5)
    th.join()
    v = sysinfo.view()
    json.dumps(v)
    cpu = list(v["spark"]["proc_cpu"])
    print("proc_cpu per second:", [round(x) for x in cpu])
    assert max(cpu) > 60, "proc_cpu did not see the busy loop"
    n = v["now"]
    for k in ("rss_mb", "mem_total_mb", "mem_used_pct", "load1", "threads", "fds", "disk_free_gb"):
        assert n[k] is not None and n[k] >= 0, k
    assert 0 <= n["mem_used_pct"] <= 100

    # a failing sample must not stop the sampler
    real = sysinfo._meminfo
    sysinfo._meminfo = boom
    await asyncio.sleep(2.2)
    sysinfo._meminfo = real
    before = len(sysinfo.history)
    await asyncio.sleep(2.2)
    assert len(sysinfo.history) > before, "sampler died after a failing sample"
    task.cancel()
    print("PASS")


asyncio.run(main())
