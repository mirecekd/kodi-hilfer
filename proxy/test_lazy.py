# proxy/test_lazy.py
"""Lazy read-ahead test: a client that takes 1 MB and leaves must not cause the relay to read
tens of MB from upstream; a client that stays must unlock full read-ahead after LAZY_MB.
Run next to relay.py: python3 test_lazy.py
"""
import asyncio
import os
import re
import socket
import subprocess
import sys
import tempfile
import time

RELAY, UP = 13131, 18082


async def upstream(r, w):
    await r.read(4096)
    w.write(b"HTTP/1.1 200 OK\r\n\r\n")
    try:
        while True:
            w.write(b"x" * 65536)
            await w.drain()
    except OSError:
        return


def probe(read_bytes, linger):
    s = socket.socket()
    # tiny receive buffer: on loopback the kernel would otherwise swallow tens of MB for a client
    # that is not reading, and "delivered" would say nothing about what the client really took
    s.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 65536)
    s.connect(("127.0.0.1", RELAY))
    s.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % UP)
    s.recv(4096)
    s.sendall(b"GET /f HTTP/1.1\r\n\r\n")
    got = 0
    while got < read_bytes:
        got += len(s.recv(65536))
    time.sleep(linger)
    s.close()


def closed_up_mb(text):
    return [int(m) for m in re.findall(r"closed up=(\d+)MB", text)]


async def main():
    await asyncio.start_server(upstream, "127.0.0.1", UP)
    env = dict(os.environ, PORT=str(RELAY), PORTS=str(UP), BUF_MB="256", LAZY_MB="2", LAZY_SEC="3",
               RATE_MBIT="800", BIND="127.0.0.1", MAX_CONN="20")
    with tempfile.TemporaryFile("w+") as logf:
        p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=logf, stderr=subprocess.STDOUT)
        await asyncio.sleep(1)
        loop = asyncio.get_running_loop()
        for _ in range(10):  # short probes: take 1 MB, stay 1 s
            await loop.run_in_executor(None, probe, 1 << 20, 1.0)
        await loop.run_in_executor(None, probe, 12 << 20, 5.0)  # real playback: 12 MB, stays 5 s
        await asyncio.sleep(1)
        p.terminate()
        p.wait()
        logf.seek(0)
        text = logf.read()
    ups = closed_up_mb(text)
    probes, real = ups[:10], ups[10:]
    print("probe connections read from upstream (MB):", probes)
    print("real connection read from upstream (MB):", real)
    assert len(ups) == 11, "not all connections closed"
    assert max(probes) <= 10, "probe pre-read too much (lazy mode broken)"
    assert real and real[0] >= 40, "read-ahead did not unlock after LAZY_MB"
    print("PASS")


asyncio.run(main())
