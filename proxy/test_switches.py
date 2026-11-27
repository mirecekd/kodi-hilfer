# proxy/test_switches.py
"""Switches of config.py as seen by a real relay process: rate_mbit=0, stats=false, log_every=0,
and a --port flag beating the PORT env variable. Run next to relay.py: python3 test_switches.py
"""
import contextlib
import os
import socket
import subprocess
import sys
import tempfile
import threading
import time

PORT, FLAG_PORT, UP = 13141, 13142, 18084
BODY = 8 << 20


def upstream_server():
    srv = socket.socket()
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", UP))
    srv.listen(8)

    def serve(c):
        try:
            c.recv(4096)
            c.sendall(b"HTTP/1.1 200 OK\r\n\r\n")
            sent = 0
            while sent < BODY:
                c.sendall(b"x" * 65536)
                sent += 65536
                if sent > 2 << 20:
                    time.sleep(0.05)  # trickle, so the connection lives long enough for rate lines
        except OSError:
            pass
        finally:
            c.close()

    def accept():
        while True:
            c, _ = srv.accept()
            threading.Thread(target=serve, args=(c,), daemon=True).start()

    threading.Thread(target=accept, daemon=True).start()


@contextlib.contextmanager
def relay(*flags, **env_extra):
    out = {"text": ""}
    env = dict(os.environ, PORT=str(PORT), BIND="127.0.0.1", BUF_MB="16", PORTS="*", LAZY="off")
    env.update(env_extra)
    with tempfile.TemporaryFile("w+") as logf:
        p = subprocess.Popen([sys.executable, "-u", "relay.py", *flags], env=env, stdout=logf,
                             stderr=subprocess.STDOUT)
        try:
            time.sleep(1)
            yield out
        finally:
            p.terminate()
            p.wait()
            logf.seek(0)
            out["text"] = logf.read()


def http_get(port, path):
    s = socket.create_connection(("127.0.0.1", port), timeout=5)
    s.sendall(f"GET {path} HTTP/1.1\r\nHost: x\r\n\r\n".encode())
    data = b""
    while True:
        d = s.recv(65536)
        if not d:
            break
        data += d
    s.close()
    return data


def download(port, seconds):
    """CONNECT through the relay, read the whole body, keep the connection open for `seconds`."""
    s = socket.create_connection(("127.0.0.1", port), timeout=10)
    s.sendall(b"CONNECT 127.0.0.1:%d HTTP/1.1\r\n\r\n" % UP)
    s.recv(4096)
    s.sendall(b"GET /f HTTP/1.1\r\n\r\n")
    got, t0 = 0, time.time()
    while got < BODY:
        d = s.recv(65536)
        if not d:
            break
        got += len(d)
    time.sleep(max(0, seconds - (time.time() - t0)))
    s.close()
    return got


upstream_server()

# 1) rate_mbit=0 means no limit: 8 MB flow quickly (a literal 0 rate would divide by zero)
t0 = time.time()
with relay(RATE_MBIT="0") as log:
    got = download(PORT, 1)
assert got >= BODY and time.time() - t0 < 15, f"rate_mbit=0 did not stream ({got} bytes)"
assert "Traceback" not in log["text"] and "unlimited" in log["text"], "rate_mbit=0 failed in the relay"

# 2) stats=false: both stats URLs answer 404
with relay(STATS="false"):
    for path in ("/stats", "/stats.json"):
        assert b" 404 " in http_get(PORT, path).split(b"\r\n", 1)[0] + b" ", f"{path} should be 404"
with relay():
    assert b" 200 " in http_get(PORT, "/stats.json").split(b"\r\n", 1)[0] + b" ", "stats default should be on"

# 3) log_every=0 prints no rate lines; the default (5) does
with relay(LOG_EVERY="0") as log:
    download(PORT, 7)
assert " up " not in log["text"] and " closed " in log["text"], "log_every=0 still printed rate lines"
with relay(LOG_EVERY="2") as log:
    download(PORT, 5)
assert " up " in log["text"], "log_every=2 printed no rate line"

# 4) --port flag beats the PORT env variable
with relay("--port", str(FLAG_PORT)):
    assert b"200" in http_get(FLAG_PORT, "/stats.json").split(b"\r\n", 1)[0], "flag port not listening"
    try:
        socket.create_connection(("127.0.0.1", PORT), timeout=1).close()
        raise AssertionError("env port still listening")
    except OSError:
        pass
print("PASS")
