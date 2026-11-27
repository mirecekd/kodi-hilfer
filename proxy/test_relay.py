# proxy/test_relay.py
"""Regression test: abrupt client disconnects must not leak connections or print asyncio errors.
Run next to relay.py: python3 test_relay.py   (works on python 3.8+)
Half of the clients use CONNECT (what Kodi does for https), half use plain GET.
"""
import asyncio
import os
import socket
import struct
import subprocess
import sys
import tempfile

RELAY, UP, N = 13129, 18081, 30


async def upstream(r, w):
    await r.read(4096)
    w.write(b"HTTP/1.1 200 OK\r\n\r\n")
    try:
        while True:
            w.write(b"x" * 65536)
            await w.drain()
    except OSError:
        return


def client(read_bytes, rst, connect):
    s = socket.create_connection(("127.0.0.1", RELAY))
    if connect:
        s.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % UP)
        s.recv(4096)  # 200 Connection established
        s.sendall(b"GET /f HTTP/1.1\r\n\r\n")
    else:
        s.sendall(b"GET http://127.0.0.1:%d/f HTTP/1.1\r\nHost: x\r\n\r\n" % UP)
    got = 0
    while got < read_bytes:
        got += len(s.recv(65536))
    if rst:
        s.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER, struct.pack("ii", 1, 0))
    s.close()


async def main():
    await asyncio.start_server(upstream, "127.0.0.1", UP)
    # BUF_MB=1 so the queue is full almost at once, which is the state seen in production
    env = dict(os.environ, PORT=str(RELAY), PORTS=str(UP), BUF_MB="1", RATE_MBIT="800",
               BIND="127.0.0.1", MAX_CONN="8")
    with tempfile.TemporaryFile("w+") as logf:
        p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=logf, stderr=subprocess.STDOUT)
        await asyncio.sleep(1)
        loop = asyncio.get_running_loop()
        for i in range(N):
            await loop.run_in_executor(None, client, (1, 1 << 19, 4 << 20)[i % 3], i % 2 == 0, i % 4 < 2)
            await asyncio.sleep(0.05)
        await asyncio.sleep(3)
        p.terminate()
        p.wait()
        logf.seek(0)
        text = logf.read()
    bad = [ln for ln in text.splitlines() if any(k in ln for k in ("destroyed", "Unhandled", "RuntimeError", "Traceback"))]
    closed = text.count(" closed ")
    print(f"closed={closed}/{N} bad_lines={len(bad)}")
    for ln in bad[:4]:
        print("  ", ln[:130])
    assert closed == N and not bad, "FAIL"
    print("PASS")


asyncio.run(main())
