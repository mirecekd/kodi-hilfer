# proxy/diskq.py
"""Byte FIFO: a small RAM head in front of an unlinked ring file on disk.

While the consumer keeps up (the common case: Kodi reads as fast as data arrives) bytes never touch
the disk. Only when more than `head` bytes wait, the overflow goes into the ring file, which can
hold up to `cap` bytes in total. Order is kept: disk part first, then the RAM tail.

One producer (put/finish) and one consumer (get) only. The file is unlinked at creation, so
nothing is left behind after close() or a crash.
"""
import asyncio
import os
import tempfile
from collections import deque

CHUNK = 262144   # 256 kB: fewer thread hops and asyncio callbacks per MB (was 64 kB)
HEAD = 8 << 20   # bytes kept in RAM before anything is written to disk


def _pwrite_all(fd, data, off):
    mv = memoryview(data)
    while mv:
        n = os.pwrite(fd, mv, off)
        mv, off = mv[n:], off + n


def _pread_all(fd, n, off):
    out = b""
    while len(out) < n:
        part = os.pread(fd, n - len(out), off + len(out))
        if not part:
            raise OSError("ring file shorter than expected")
        out += part
    return out


class Budget:
    """Shared RAM allowance for the queues of all connections (ram mode). A queue that would exceed it
    waits in put(), which slows the upstream read down: back-pressure, no connection is dropped."""

    def __init__(self, limit):
        self.limit, self.used = limit, 0
        self.freed = asyncio.Event()

    def has(self, n):
        return self.used + n <= self.limit

    def take(self, n):
        self.used += n

    def give(self, n):
        self.used -= n
        self.freed.set()


class DiskQueue:
    def __init__(self, cap, directory=None, head=HEAD, budget=None):
        self.cap, self.head, self.budget = cap, head, budget
        self.fd = None   # the file is created on the first overflow
        self.dir = directory
        self.ram = deque()          # chunks that never went to disk (kept in order after the disk part)
        self.ram_bytes = 0
        self.w = self.r = 0         # ring counters: bytes on disk (written / read); position = counter % cap
        self.moving = False         # True while the RAM tail is being moved to disk: get() must wait
        self.eof = False
        self.data = asyncio.Event()
        self.space = asyncio.Event()

    def size(self):
        return (self.w - self.r) + self.ram_bytes

    def _disk_bytes(self):
        return self.w - self.r

    def _open(self):
        fd, path = tempfile.mkstemp(dir=self.dir, prefix="q")
        try:
            os.unlink(path)   # the open fd keeps the file alive; nothing is left behind on a crash
        except OSError:
            os.close(fd)
            raise
        self.fd = fd

    def _write(self, data, pos):
        off = pos % self.cap
        first = min(len(data), self.cap - off)
        _pwrite_all(self.fd, data[:first], off)
        if first < len(data):
            _pwrite_all(self.fd, data[first:], 0)

    def _read(self, n, pos):
        off = pos % self.cap
        first = min(n, self.cap - off)
        out = _pread_all(self.fd, first, off)
        return out + _pread_all(self.fd, n - first, 0) if first < n else out

    async def put(self, data):
        while self.cap - self.size() < len(data) or (self.budget and not self.budget.has(len(data))):
            self.space.clear()
            if self.budget:
                self.budget.freed.clear()
                # wake up on either event: this queue was drained, or any other queue gave memory back
                waits = {asyncio.ensure_future(self.space.wait()), asyncio.ensure_future(self.budget.freed.wait())}
                try:
                    await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                finally:
                    for w in waits:
                        w.cancel()   # never leave the loser of the race pending
            else:
                await self.space.wait()
        if self._disk_bytes() == 0 and self.ram_bytes + len(data) <= self.head:
            self.ram.append(data)            # fast path: nothing on disk, still room in RAM
            self.ram_bytes += len(data)
            if self.budget:
                self.budget.take(len(data))
            self.data.set()
        else:
            # keep order: RAM tail moves behind the disk part, then the new data goes to disk too
            if self.fd is None:
                self._open()
            loop = asyncio.get_running_loop()
            self.moving = True
            try:
                while self.ram:
                    chunk = self.ram.popleft()
                    self.ram_bytes -= len(chunk)
                    await loop.run_in_executor(None, self._write, chunk, self.w)
                    self.w += len(chunk)
                await loop.run_in_executor(None, self._write, data, self.w)
                self.w += len(data)
            finally:
                self.moving = False
                self.data.set()

    def finish(self):
        self.eof = True
        self.data.set()

    async def get(self):
        """Next chunk, or b"" once the producer finished and everything was read."""
        while self.size() == 0 or self.moving:
            if self.eof and self.size() == 0:
                return b""
            self.data.clear()
            await self.data.wait()
        if self._disk_bytes() > 0:
            n = min(CHUNK, self._disk_bytes())
            buf = await asyncio.get_running_loop().run_in_executor(None, self._read, n, self.r)
            self.r += n
        else:
            buf = self.ram.popleft()
            self.ram_bytes -= len(buf)
            if self.budget:
                self.budget.give(len(buf))
        self.space.set()
        return buf

    def close(self):
        if self.budget and self.ram_bytes:   # a closed queue gives its remaining RAM back
            self.budget.give(self.ram_bytes)
            self.ram.clear()
            self.ram_bytes = 0
        if self.fd is not None:
            os.close(self.fd)
