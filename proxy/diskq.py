# proxy/diskq.py
"""Byte FIFO backed by an unlinked ring file: RAM stays small, the disk holds up to `cap` bytes.

One producer (put/finish) and one consumer (get) only. The file is unlinked at creation,
so nothing is left behind after close() or a crash.
"""
import asyncio
import os
import tempfile

CHUNK = 65536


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


class DiskQueue:
    def __init__(self, cap, directory=None):
        self.cap = cap
        self.fd, path = tempfile.mkstemp(dir=directory, prefix="q")
        os.unlink(path)
        self.w = self.r = 0   # monotonic byte counters; position in file = counter % cap
        self.eof = False
        self.data = asyncio.Event()
        self.space = asyncio.Event()

    def size(self):
        return self.w - self.r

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
        while self.cap - self.size() < len(data):
            self.space.clear()
            await self.space.wait()
        await asyncio.get_running_loop().run_in_executor(None, self._write, data, self.w)
        self.w += len(data)
        self.data.set()

    def finish(self):
        self.eof = True
        self.data.set()

    async def get(self):
        """Next chunk, or b"" once the producer finished and everything was read."""
        while self.size() == 0:
            if self.eof:
                return b""
            self.data.clear()
            await self.data.wait()
        n = min(CHUNK, self.size())
        buf = await asyncio.get_running_loop().run_in_executor(None, self._read, n, self.r)
        self.r += n
        self.space.set()
        return buf

    def close(self):
        os.close(self.fd)
