# proxy/test_budget.py
"""Shared RAM budget (ram mode): the total of all queues never exceeds the limit, producers wait
instead of failing, content stays intact, memory is given back when a queue is drained or closed,
and no task is left pending. Run: python3 test_budget.py
"""
import asyncio
import hashlib
import os

import diskq

LIMIT = 6 << 20


async def run_queue(budget, src, slow):
    q = diskq.DiskQueue(64 << 20, None, head=64 << 20, budget=budget)
    h, n = hashlib.sha256(), 0

    async def prod():
        for i in range(0, len(src), 262144):
            await q.put(src[i:i + 262144])
        q.finish()

    t = asyncio.ensure_future(prod())
    while True:
        d = await q.get()
        if not d:
            break
        h.update(d)
        n += len(d)
        if slow:
            await asyncio.sleep(0.002)
    await t
    q.close()
    return n, h.hexdigest()


async def main():
    budget = diskq.Budget(LIMIT)
    peak = [0]

    async def watch():
        while True:
            peak[0] = max(peak[0], budget.used)
            await asyncio.sleep(0.001)

    w = asyncio.ensure_future(watch())
    srcs = [os.urandom(1 << 20) * 20 for _ in range(4)]          # 4 connections x 20 MB through a 6 MB budget
    res = await asyncio.wait_for(asyncio.gather(*[run_queue(budget, s, i % 2 == 0) for i, s in enumerate(srcs)]), 60)
    w.cancel()
    for (n, hx), s in zip(res, srcs):
        assert n == len(s) and hx == hashlib.sha256(s).hexdigest(), "content mismatch under a shared budget"
    assert peak[0] <= LIMIT, f"budget exceeded: peak {peak[0] >> 20} MB > {LIMIT >> 20} MB"
    assert budget.used == 0, f"budget leaked {budget.used} bytes"
    print(f"4 x 20 MB through a {LIMIT >> 20} MB budget: peak {peak[0] / 1048576:.1f} MB, leaked {budget.used} B")

    # a queue that is closed with data still inside gives its memory back
    b2 = diskq.Budget(LIMIT)
    q = diskq.DiskQueue(64 << 20, None, head=64 << 20, budget=b2)
    await q.put(b"x" * 1000000)
    assert b2.used == 1000000
    q.close()
    assert b2.used == 0, "close() did not return the memory"

    # a producer blocked on the budget is released by ANOTHER queue freeing memory
    b3 = diskq.Budget(300000)
    a = diskq.DiskQueue(64 << 20, None, head=64 << 20, budget=b3)
    b = diskq.DiskQueue(64 << 20, None, head=64 << 20, budget=b3)
    await a.put(b"a" * 250000)
    blocked = asyncio.ensure_future(b.put(b"b" * 250000))
    await asyncio.sleep(0.2)
    assert not blocked.done(), "put() did not wait for budget"
    await a.get()                                                 # queue a frees 250 kB
    await asyncio.wait_for(blocked, 2)
    a.close()
    b.close()

    await asyncio.sleep(0.1)
    pending = [t for t in asyncio.all_tasks() if t is not asyncio.current_task()]
    assert not pending, f"{len(pending)} tasks left pending"
    print("PASS")


asyncio.run(main())
