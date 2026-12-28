# proxy/test_reject.py
"""PORTS=* lets any target port through; a refused connection (proxy full, port not allowed)
must be logged and appear in the event list instead of vanishing. Run: python3 test_reject.py
"""
import asyncio
import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import time

RELAY, UP = 13132, 18083


async def upstream(r, w):
    await r.read(4096)
    w.write(b"HTTP/1.1 200 OK\r\n\r\n")
    try:
        while True:
            w.write(b"x" * 65536)
            await w.drain()
    except OSError:
        return


def connect(port):
    s = socket.create_connection(("127.0.0.1", RELAY))
    s.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % port)
    return s, s.recv(4096)


@contextlib.contextmanager
def relay(**extra):
    """Run relay.py; yields a dict whose "text" holds the log once the block has ended."""
    out = {"text": ""}
    env = dict(os.environ, PORT=str(RELAY), BIND="127.0.0.1", BUF_MB="4", **extra)
    with tempfile.TemporaryFile("w+") as logf:
        p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=logf, stderr=subprocess.STDOUT)
        try:
            time.sleep(1)
            yield out
        finally:
            p.terminate()
            p.wait()
            logf.seek(0)
            out["text"] = logf.read()


async def main():
    await asyncio.start_server(upstream, "127.0.0.1", UP)
    loop = asyncio.get_running_loop()

    # 1) default PORTS (80,443): the test port is refused, loudly
    with relay(PORTS="80,443") as log:
        s, first = await loop.run_in_executor(None, connect, UP)
        s.close()
    assert b"403" in first and "REJECT" in log["text"] and f"port {UP} not allowed" in log["text"], \
        "port reject not logged"

    # 2) PORTS=*: the same port passes
    with relay(PORTS="*"):
        s, first = await loop.run_in_executor(None, connect, UP)
        s.close()
    assert b"200" in first, "PORTS=* did not allow the port"

    # 3) proxy full: the third connection is dropped and logged
    with relay(PORTS="*", MAX_CONN="2") as log:
        held = [await loop.run_in_executor(None, connect, UP) for _ in range(2)]
        try:
            s3 = socket.create_connection(("127.0.0.1", RELAY))
            s3.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % UP)
            got = s3.recv(4096)   # closed without an answer
            s3.close()
        except OSError:
            got = b""
        await asyncio.sleep(0.5)
        for s, _ in held:
            s.close()
    assert got == b"" and "proxy full" in log["text"], "full proxy reject not logged"

    # 4) proxy full, then a slot frees up: the waiting connection is served
    with relay(PORTS="*", MAX_CONN="1") as log:
        held, _ = await loop.run_in_executor(None, connect, UP)
        waiting = loop.run_in_executor(None, connect, UP)
        await asyncio.sleep(1)
        assert not waiting.done(), "connection over the limit did not wait"
        held.close()
        s, first = await asyncio.wait_for(waiting, 5)
        s.close()
    assert b"200" in first and "proxy full" not in log["text"], "freed slot not given to the waiting one"

    # 5) a failed connect names the target in the error line (nothing listens on UP + 1)
    with relay(PORTS="*") as log:
        s, _ = await loop.run_in_executor(None, connect, UP + 1)
        s.close()
    assert f"(127.0.0.1:{UP + 1})" in log["text"], "error line does not name the target"
    print("PASS")


asyncio.run(main())
