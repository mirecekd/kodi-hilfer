# proxy/test_route.py
"""DIRECT_HOSTS matching and routing: exact host, *. sub-domains only, . domain plus sub-domains,
case and trailing dot, look-alike hosts must not match; end to end the listed host bypasses the
upstream while another host still goes through it. Run: python3 test_route.py
"""
import asyncio
import os
import subprocess
import sys
import time

import route

P = route.parse_patterns


def unit():
    assert P(" API.example.com , *.cdn.example.com,,.example.org. ") == ["api.example.com", "*.cdn.example.com", ".example.org"]
    assert P("") == [] and P(None) == []
    exact = P("api.example.com")
    assert route.is_direct("api.example.com", exact) and route.is_direct("API.EXAMPLE.COM.", exact)
    assert not route.is_direct("example.com", exact), "exact pattern must not match the parent"
    assert not route.is_direct("xapi.example.com", exact), "a longer name ending the same way must not match"
    assert not route.is_direct("api.example.com.evil.com", exact)
    star = P("*.example.com")
    assert route.is_direct("a.example.com", star) and route.is_direct("a.b.example.com", star)
    assert not route.is_direct("example.com", star), "*. means sub-domains only"
    assert not route.is_direct("badexample.com", star), "*. must respect the dot boundary"
    dom = P(".example.com")
    assert route.is_direct("example.com", dom) and route.is_direct("x.example.com", dom)
    assert not route.is_direct("badexample.com", dom)
    assert not route.is_direct("", exact) and not route.is_direct(None, exact) and not route.is_direct("a.com", [])
    print("unit ok")


async def echo_server(port, tag):
    async def h(r, w):
        await r.read(4096)
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n%s" % (len(tag), tag))
        await w.drain()
        w.close()
    return await asyncio.start_server(h, "127.0.0.1", port)


async def fake_socks(port, seen):
    """A SOCKS5 server that answers every CONNECT with `via-socks`, whatever the target, and records it."""
    async def h(r, w):
        await r.readexactly(3)
        w.write(b"\x05\x00")
        req = await r.readexactly(4)
        n = (await r.readexactly(1))[0]
        host = (await r.readexactly(n)).decode()
        await r.readexactly(2)
        seen.append(host)
        w.write(b"\x05\x00\x00\x01\x00\x00\x00\x00\x00\x00")
        await r.read(4096)
        w.write(b"HTTP/1.1 200 OK\r\nContent-Length: 9\r\n\r\nvia-socks")
        await w.drain()
        w.close()
        _ = req
    return await asyncio.start_server(h, "127.0.0.1", port)


async def fetch(proxy_port, host, port):
    r, w = await asyncio.open_connection("127.0.0.1", proxy_port)
    w.write(b"CONNECT %s:%d HTTP/1.1\r\n\r\n" % (host.encode(), port))
    await r.readuntil(b"\r\n\r\n")
    w.write(b"GET / HTTP/1.1\r\nHost: x\r\n\r\n")
    data = await asyncio.wait_for(r.read(4096), 8)
    w.close()
    return data.split(b"\r\n\r\n", 1)[-1]


async def e2e():
    seen = []
    direct_srv = await echo_server(18701, b"direct-ok")
    socks_srv = await fake_socks(18702, seen)
    env = dict(os.environ, PORT="13701", BIND="127.0.0.1", ALLOW="127.0.0.1/32", PORTS="*", STATS="0", SYSINFO="0",
               LOG_EVERY="0", SOCKS="127.0.0.1:18702", DIRECT_HOSTS="localhost", LAZY="0", QUEUE_MODE="ram", BUF_MB="8")
    p = subprocess.Popen([sys.executable, "-u", "relay.py"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    await asyncio.sleep(1.2)
    try:
        got_direct = await fetch(13701, "localhost", 18701)       # listed -> straight to the echo server
        got_socks = await fetch(13701, "other.invalid", 18701)    # not listed -> through the fake SOCKS server
    finally:
        p.terminate()
        p.wait()
        direct_srv.close()
        socks_srv.close()
    assert got_direct == b"direct-ok", got_direct
    assert got_socks == b"via-socks", got_socks
    assert seen == ["other.invalid"], f"the SOCKS server saw {seen}: the direct host must never reach it"
    print("e2e ok: direct host bypassed the SOCKS server, the other one went through it")


unit()
asyncio.run(e2e())
print("PASS")
