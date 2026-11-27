# proxy/socks5.py
"""Minimal SOCKS5 CONNECT client: username/password auth, target sent as a domain name
so the SOCKS server resolves it (and picks the CDN node closest to itself)."""
import asyncio
import struct


async def open_via_socks(proxy, host, port, user, password, timeout=10):
    r, w = await asyncio.wait_for(asyncio.open_connection(*proxy), timeout)
    try:
        w.write(b"\x05\x01\x02")
        if await asyncio.wait_for(r.readexactly(2), timeout) != b"\x05\x02":
            raise OSError("socks: username auth refused")
        u, p = user.encode(), password.encode()
        w.write(b"\x01" + bytes([len(u)]) + u + bytes([len(p)]) + p)
        if (await asyncio.wait_for(r.readexactly(2), timeout))[1] != 0:
            raise OSError("socks: bad credentials")
        h = host.encode()
        w.write(b"\x05\x01\x00\x03" + bytes([len(h)]) + h + struct.pack(">H", port))
        rep = await asyncio.wait_for(r.readexactly(4), timeout)
        if rep[1] != 0:
            raise OSError(f"socks: connect failed, code {rep[1]}")
        skip = {1: 4, 4: 16}.get(rep[3])
        if skip is None:  # ATYP 3: length-prefixed domain
            skip = (await r.readexactly(1))[0]
        await r.readexactly(skip + 2)  # bound address + port, not needed
        return r, w
    except BaseException:
        w.close()
        raise
