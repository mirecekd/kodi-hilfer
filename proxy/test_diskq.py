# proxy/test_diskq.py
"""DiskQueue: order and content survive RAM-only, RAM-to-disk spill, ring wrap and a slow consumer;
nothing touches the disk while the consumer keeps up; the file is unlinked. Run: python3 test_diskq.py
"""
import asyncio
import hashlib
import os
import tempfile

import diskq


async def pump(src, cap, head, chunk, slow, qdir):
    q = diskq.DiskQueue(cap, qdir, head=head)
    hs, hd, n = hashlib.sha256(src), hashlib.sha256(), 0
    spilled = False

    async def prod():
        for i in range(0, len(src), chunk):
            await q.put(src[i:i + chunk])
        q.finish()

    t = asyncio.ensure_future(prod())
    while True:
        d = await q.get()
        if not d:
            break
        hd.update(d)
        n += len(d)
        spilled = spilled or q.fd is not None
        if slow and n % (1 << 20) < chunk:
            await asyncio.sleep(0.005)
    await t
    leaked = []
    if q.fd is not None:
        leaked = [f for f in os.listdir(qdir) if f.startswith("q")]   # unlinked at creation: must be empty
    q.close()
    assert n == len(src) and hd.hexdigest() == hs.hexdigest(), "content mismatch"
    assert not leaked, f"queue file left behind: {leaked}"
    return spilled


async def main():
    src = os.urandom(1 << 20) * 24 + b"tail"          # 24 MB + 4 bytes (odd end)
    with tempfile.TemporaryDirectory() as d:
        # 1) consumer keeps up and the RAM head is big enough: the ring file must never be created
        assert await pump(src, 64 << 20, 32 << 20, 262144, False, d) is False, "disk used although everything fits in RAM"
        q = diskq.DiskQueue(64 << 20, d, head=32 << 20)
        await q.put(b"x" * 1000)
        assert q.fd is None, "disk used although everything fits in the RAM head"
        assert await q.get() == b"x" * 1000
        q.close()
        # 1b) a waiting consumer must wake up on put() alone, without finish() (this hung the real proxy)
        q = diskq.DiskQueue(64 << 20, d, head=32 << 20)
        waiter = asyncio.ensure_future(q.get())
        await asyncio.sleep(0.05)
        await q.put(b"y" * 500)
        assert await asyncio.wait_for(waiter, 2) == b"y" * 500, "consumer not woken by put()"
        waiter = asyncio.ensure_future(q.get())
        await asyncio.sleep(0.05)
        spill = diskq.DiskQueue(64 << 20, d, head=100)
        w2 = asyncio.ensure_future(spill.get())
        await asyncio.sleep(0.05)
        await spill.put(b"z" * 500)           # bigger than head: goes to disk, must wake the consumer too
        assert await asyncio.wait_for(w2, 2) == b"z" * 500, "consumer not woken by a spilled put()"
        waiter.cancel()
        spill.close()
        q.close()
        # 2) tiny head forces spill; slow consumer fills the ring, small ring forces wrap-around
        assert await pump(src, 3 << 20, 1 << 20, 262144 + 777, True, d) is True
        # 3) odd chunk sizes, head smaller than one chunk
        assert await pump(src, 5 << 20, 1000, 100003, True, d) is True
        # 4) order across the RAM -> disk switch: first items in RAM, then overflow, then drain everything
        q = diskq.DiskQueue(16 << 20, d, head=300000)
        items = [bytes([i]) * 100000 for i in range(8)]
        for it in items:
            await q.put(it)
        assert q.fd is not None and q.size() == 800000
        got = b""
        for _ in range(100):
            if q.size() == 0:
                break
            got += await q.get()
        assert got == b"".join(items), "order broken at the RAM/disk boundary"
        q.close()
        # 5) ram mode (head = cap): a slow consumer fills the whole queue, the file is never created, content intact,
        #    and a full queue blocks put() until the consumer takes data (back-pressure instead of spilling)
        cap = 4 << 20
        assert await pump(src, cap, cap, 262144, True, d) is False, "ram mode touched the disk"
        q = diskq.DiskQueue(cap, d, head=cap)
        for _ in range(cap // 262144):
            await q.put(b"r" * 262144)
        blocked = asyncio.ensure_future(q.put(b"s" * 262144))
        await asyncio.sleep(0.2)
        assert not blocked.done(), "put() did not block on a full RAM queue"
        assert q.fd is None, "file created on a full RAM queue"
        await q.get()
        await asyncio.wait_for(blocked, 2)
        assert q.fd is None
        q.close()
    print("PASS")


asyncio.run(main())
