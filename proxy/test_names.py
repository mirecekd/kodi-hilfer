# proxy/test_names.py
"""The stats page shows the scheme and, when known, the file name. A plain http redirect hands the
name on to the https connection to the same domain; tokens never show up. Run: python3 test_names.py
"""
import asyncio
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

import names

RELAY, UP = 13133, 18085
MUST_NOT_SHOW = "s3cr3t"   # stands in for a URL token


def units():
    assert names.file_name(f"http://a/file?token={MUST_NOT_SHOW}&file=x&filename=My%20Film&name=y") == "My Film"
    assert names.file_name(f"http://a:80/1/2/Some%20Film.MKV?token={MUST_NOT_SHOW}") == "Some Film.MKV"
    assert names.file_name(f"http://a/api/search?token={MUST_NOT_SHOW}") == ""
    assert names.file_name(f"http://a/{MUST_NOT_SHOW}?sig={MUST_NOT_SHOW}") == ""
    assert names.file_name("http://a/x?filename=a%0d%0ab" + "c" * 200) == "ab" + "c" * 148
    moved = b"HTTP/1.1 302 Found\r\nlocation: https://storage5.example.net/f\r\n\r\n"
    names.remember("c1", "A", moved)
    assert names.lookup("c1", "prg-c2-storage5.example.net") == "A"
    assert names.lookup("c2", "storage5.example.net") == ""   # another client
    assert names.lookup("c1", "example.org") == ""
    names.remember("c3", "B", moved.replace(b"302 Found", b"200 OK"))
    assert names.lookup("c3", "storage5.example.net") == ""


async def upstream(r, w):
    if (await r.read(4096)).startswith(b"GET "):
        w.write(f"HTTP/1.1 301 Moved\r\nLocation: https://localhost/f?token={MUST_NOT_SHOW}\r\n"
                f"Content-Length: 0\r\n\r\n".encode())
    await r.read()   # keep the connection open so that it stays listed
    w.close()


def request(head):
    s = socket.create_connection(("127.0.0.1", RELAY), timeout=5)
    s.sendall(head.encode() + b"\r\n\r\n")
    assert s.recv(4096).startswith(b"HTTP/1.1 ")
    return s


def stats():
    with urllib.request.urlopen(f"http://127.0.0.1:{RELAY}/stats.json", timeout=5) as r:
        return r.read().decode()


def check(logf):
    plain = request(f"GET http://127.0.0.1:{UP}/file?filename=My%20Film&token={MUST_NOT_SHOW} HTTP/1.1")
    tls = request(f"CONNECT localhost:{UP} HTTP/1.1")
    time.sleep(0.2)
    text = stats()
    got = {c["host"]: (c["scheme"], c["name"]) for c in json.loads(text)["conns"]}
    assert got == {"127.0.0.1": ("http", "My Film"), "localhost": ("https", "My Film")}, got
    plain.close()
    tls.close()
    logf.seek(0)
    assert MUST_NOT_SHOW not in text + stats() + logf.read()


async def main():
    srv = await asyncio.start_server(upstream, "127.0.0.1", UP)
    env = dict(os.environ, PORT=str(RELAY), BIND="127.0.0.1", BUF_MB="4", PORTS="*")
    with tempfile.TemporaryFile("w+") as logf:
        p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=logf, stderr=subprocess.STDOUT)
        try:
            await asyncio.sleep(1)
            await asyncio.to_thread(check, logf)
        finally:
            p.terminate()
            p.wait(5)
            srv.close()


units()
asyncio.run(main())
print("PASS")
