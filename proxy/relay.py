# proxy/relay.py
"""HTTP/CONNECT proxy with a deep read-ahead buffer per connection.

Kodi -> proxy (LAN) -> [SOCKS on dev] -> hosting. The proxy pulls from the hosting into a disk
queue (see pipe.py), so a short Starlink dropout is hidden from the player. HTTPS stays
end-to-end encrypted (plain CONNECT tunnel). GET /stats shows live state (stats.py).
All settings come from config.py (defaults, env, flags); see `python3 relay.py --help`.
"""
import asyncio
import ipaddress
from urllib.parse import urlsplit

import config
import names
import route
import state
import version
from pipe import log, pipe
from socks5 import open_via_socks

CFG = {}      # set once by main() from config.load()
ALLOW = []    # ip_network objects made from CFG["allow"]
TUNNEL = None  # tunnel.Tunnel when SSH_HOST or TLS_HOST is set
CHUNK = 262144   # keep in step with diskq.CHUNK
SLOT_WAIT = 10   # seconds a connection over MAX_CONN waits for a free slot (bursts of add-on searches)
SLOTS = asyncio.Semaphore(64)   # main() sizes it to MAX_CONN
seq = 0


def reject(peer, why):
    """Refused connections used to vanish silently; now they show up in the log and on /stats."""
    log(peer, "REJECT", why)
    state.event(0, "REJECT", f"{peer}: {why}"[:120])


async def serve_stats(cw, path):
    if CFG["stats"]:
        import stats  # only needed when someone opens the page
        status, ctype, body = stats.handle(path)
    else:
        status, ctype, body = 404, "text/plain; charset=utf-8", b"not found\n"
    cw.write(f"HTTP/1.1 {status} X\r\nContent-Type: {ctype}\r\nContent-Length: {len(body)}\r\n"
             f"Cache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + body)
    await cw.drain()


async def handle(cr, cw):
    global seq
    peer = cw.get_extra_info("peername")[0]
    if not any(ipaddress.ip_address(peer) in n for n in ALLOW):
        reject(peer, "client not in ALLOW")
        cw.close()
        return
    try:
        await asyncio.wait_for(SLOTS.acquire(), SLOT_WAIT)
    except TimeoutError:
        reject(peer, f"proxy full ({CFG['max_conn']} connections, no free slot in {SLOT_WAIT} s)")
        cw.close()
        return
    uw = None
    cid = None
    dest = ""   # " (host:port)" for the error line, once the request is parsed
    try:
        try:
            head = await asyncio.wait_for(cr.readuntil(b"\r\n\r\n"), 10)
        except asyncio.IncompleteReadError:
            return  # client connected and left without a request (browser preconnect), not an error
        method, target, _ = head.split(b"\r\n", 1)[0].decode("latin1").split(" ", 2)
        if method == "GET" and target.startswith("/"):  # a browser talking to the proxy itself
            await serve_stats(cw, target)
            return
        if method == "CONNECT":
            host, _, port = target.rpartition(":")
        else:  # shortcut: plain http forwards only the first request of a connection, fine for Kodi
            u = urlsplit(target)
            host, port = u.hostname, u.port or 80
        dest = f" ({host}:{port})"
        if CFG["ports"] is not None and int(port) not in CFG["ports"]:
            reject(peer, f"port {port} not allowed ({host})")
            cw.write(b"HTTP/1.1 403 Forbidden\r\n\r\n")
            return
        direct = route.is_direct(host, CFG["direct_hosts"])
        if direct:   # listed in DIRECT_HOSTS: skip the SOCKS server or tunnel, connect from here
            ur, uw = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 10)
        elif TUNNEL:
            ur, uw = await TUNNEL.open(host, int(port))
        elif CFG["socks"]:
            sh, _, sp = CFG["socks"].rpartition(":")
            ur, uw = await open_via_socks((sh, int(sp)), host, int(port), CFG["socks_user"], CFG["socks_pass"])
        else:
            ur, uw = await asyncio.wait_for(asyncio.open_connection(host, int(port)), 10)
        if method == "CONNECT":
            cw.write(b"HTTP/1.1 200 Connection established\r\n\r\n")
        else:
            uw.write(head)
        seq += 1
        cid = seq
        rec = state.open_conn(cid, peer, host, int(port), CFG["buf_mb"] << 20)
        rec["direct"] = direct
        rec["scheme"] = "http" if method != "CONNECT" or int(port) == 80 else "https"
        if method != "CONNECT":
            rec["name"] = names.file_name(target)
        else:
            rec["name"] = names.lookup(peer, host) if rec["scheme"] == "https" else ""
        await pipe(cid, cr, cw, ur, uw, f"#{cid} {peer}>{host}:{port}", rec, CFG)
    except (OSError, ValueError, TimeoutError, asyncio.IncompleteReadError) as e:  # TimeoutError is an OSError subclass on 3.11+, kept explicit
        log(peer, "error", repr(e) + dest)
        state.event(cid or 0, "ERROR", (repr(e) + dest)[:120])
    finally:
        SLOTS.release()
        if cid:
            state.close_conn(cid)
        cw.close()
        if uw:
            uw.close()


async def main(cfg):
    global CFG, ALLOW, TUNNEL, SLOTS
    CFG = cfg
    SLOTS = asyncio.Semaphore(cfg["max_conn"])
    try:
        ALLOW = [ipaddress.ip_network(n) for n in cfg["allow"]]
    except ValueError as e:
        raise SystemExit(f"bad value for ALLOW: {e}") from e
    # bind None = all interfaces (needed inside the container); access is limited by the allow list
    if cfg["ssh_host"] or cfg["tls_host"]:
        from tunnel import Tunnel
        TUNNEL = Tunnel(cfg, log)
        state.tunnel = TUNNEL
        TUNNEL.start()   # the supervisor keeps the system ssh/stunnel child running, restarts it with a back-off
    srv = await asyncio.start_server(handle, cfg["bind"], cfg["port"], limit=CHUNK)
    rate = f"{cfg['rate_mbit']:g}Mbit/s" if cfg["rate_mbit"] > 0 else "unlimited"
    if cfg["tls_host"]:
        via = f"tls {cfg['tls_host']}"
    else:
        via = f"ssh {cfg['ssh_user']}@{cfg['ssh_host']}" if cfg["ssh_host"] else (cfg["socks"] or "no")
    log(f"listening :{cfg['port']} version={version.get_version()} "
        f"buf={cfg['buf_mb']}MB(disk) lazy={cfg['lazy_mb']}MB/{cfg['lazy_sec']:g}s "
        f"upstream={via} rate={rate} stats={'on' if cfg['stats'] else 'off'} "
        f"allow={[str(n) for n in ALLOW]}")
    if cfg["stats"]:
        import stats  # only needed when stats are enabled
        stats.set_lang(cfg["ui_lang"])
    async with srv:
        sampler = None
        if cfg["sysinfo"]:
            import sysinfo
            sampler = asyncio.ensure_future(sysinfo.run(cfg["qdir"] or "/"))  # load numbers for /stats
        try:
            await srv.serve_forever()
        finally:
            if sampler:
                sampler.cancel()
            if TUNNEL:
                await TUNNEL.stop()


if __name__ == "__main__":
    asyncio.run(main(config.load()))
