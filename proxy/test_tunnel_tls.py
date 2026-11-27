# proxy/test_tunnel_tls.py
"""tunnel.py in tls mode with a fake `stunnel` (a small python script): config text and permissions, no
password in the config, ready detection, SOCKS5 session (with and without credentials), restart with
back-off, temp dir and child cleanup. Run: python3 test_tunnel_tls.py
"""
import asyncio
import os
import stat
import subprocess
import sys
import tempfile
import textwrap

import tunnel

FAKE = textwrap.dedent('''\
    #!{py}
    # fake stunnel: reads the config (argv[1]), records it, listens on "accept" and speaks SOCKS5.
    # MODE file: "ok" = stay up, "die" = log a timestamped error and exit. Auth method 2 is accepted
    # and the credentials are appended to the CREDS file.
    import os, socket, sys, threading
    conf = sys.argv[1]
    text = open(conf).read()
    with open(os.environ["FAKE_SEEN"], "a") as f:
        f.write(conf + "|" + oct(os.stat(conf).st_mode & 0o777) + "|" + oct(os.stat(os.path.dirname(conf)).st_mode & 0o777) + "\\n")
    open(os.environ["FAKE_CONF"], "w").write(text)
    if open(os.environ["FAKE_MODE"]).read().strip() == "die":
        sys.stderr.write("2026.11.27 10:00:00 LOG3[main]: Certificate verification failed\\n"); sys.exit(1)
    opts = dict(l.split(" = ", 1) for l in text.splitlines() if " = " in l)
    host, port = opts["accept"].rsplit(":", 1)
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, int(port))); srv.listen(5)
    def serve(c):
        try:
            if c.recv(3)[2] == 2:
                c.sendall(b"\\x05\\x02"); a = c.recv(262); n = a[1]
                open(os.environ["FAKE_CREDS"], "a").write(a[2:2 + n].decode() + ":" + a[3 + n:3 + n + a[2 + n]].decode() + "\\n")
                c.sendall(b"\\x01\\x00")
            else:
                c.sendall(b"\\x05\\x00")
            d = c.recv(262); c.sendall(b"\\x05\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00")
            c.sendall(b"hello " + d[5:5 + d[4]])
        finally:
            c.close()
    while True:
        c, _ = srv.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
''')

CFG = {"tls_host": "tls.example.com:8443", "tls_cert": "/k/client.pem", "tls_key": "/k/client.key", "tls_ca": "/k/ca.pem",
       "tls_socks": "", "ssh_host": "", "socks_user": "ssh-user", "socks_pass": "ssh-secret"}


async def until(pred, secs=12):
    for _ in range(int(secs * 20)):
        if pred():
            return True
        await asyncio.sleep(0.05)
    return False


def pids(pattern):
    return [int(p) for p in subprocess.run(["pgrep", "-f", pattern], capture_output=True, text=True).stdout.split()]


def put(path, text):
    with open(path, "w") as f:
        f.write(text)


def get(path):
    with open(path) as f:
        return f.read()


async def main():
    with tempfile.TemporaryDirectory() as d:
        fake = os.path.join(d, "stunnel")
        with open(fake, "w") as f:
            f.write(FAKE.format(py=sys.executable))
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
        env = {"FAKE_SEEN": "seen", "FAKE_CONF": "conf", "FAKE_MODE": "mode", "FAKE_CREDS": "creds"}
        for k, v in env.items():
            os.environ[k] = os.path.join(d, v)
        put(os.environ["FAKE_MODE"], "ok")
        anchored = f"^{sys.executable} {fake} "
        logs = []
        tun = tunnel.Tunnel(CFG, lambda *a: logs.append(" ".join(map(str, a))), bin=fake)
        assert tun.kind == "tls" and tun.status()["kind"] == "tls" and tun.status()["host"] == "tls.example.com"
        assert tunnel.Tunnel(dict(CFG, tls_host="", ssh_host="ssh.example.com"), print).status()["kind"] == "ssh"

        # 1) comes up (ready detection), SOCKS session without credentials
        tun.start()
        assert await until(lambda: tun.status()["connected"]), "tunnel never came up"
        conf = get(os.environ["FAKE_CONF"])
        for must in ("foreground = yes", "[kodi-hilfer]", "client = yes", f"accept = 127.0.0.1:{tun.port}",
                     "connect = tls.example.com:8443", "cert = /k/client.pem", "key = /k/client.key", "CAfile = /k/ca.pem",
                     "verifyChain = yes", "checkHost = tls.example.com", "sslVersionMin = TLSv1.2", "TIMEOUTidle = 3600"):
            assert must in conf.splitlines(), must
        assert "checkIP" not in conf and "password" not in conf.lower() and "secret" not in conf
        seen = get(os.environ["FAKE_SEEN"]).strip().splitlines()[-1].split("|")
        tmp = os.path.dirname(seen[0])
        assert seen[1:] == ["0o600", "0o700"], seen
        assert os.path.isdir(tmp)
        r, w = await tun.open("example.org", 80)
        assert await asyncio.wait_for(r.read(100), 5) == b"hello example.org"
        w.close()
        assert not os.path.exists(os.environ["FAKE_CREDS"]), "ssh socks credentials must not be used in tls mode"

        # 2) the child dies with an error -> down, last line without timestamp, temp dir removed, restart, back
        put(os.environ["FAKE_MODE"], "die")
        old = pids(anchored)
        assert old, "fake stunnel process not found"
        for p in old:
            os.kill(p, 9)
        assert await until(lambda: not tun.status()["connected"]), "did not notice the dead stunnel"
        assert await until(lambda: "Certificate verification failed" in tun.status()["last_error"]), tun.status()
        assert "2026" not in tun.status()["last_error"] and "LOG3" not in tun.status()["last_error"], tun.status()
        assert tun.status()["restarts"] >= 1
        assert not os.path.exists(tmp), "temp dir of the dead child was not removed"
        put(os.environ["FAKE_MODE"], "ok")
        assert await until(lambda: tun.status()["connected"], 40), "did not reconnect after back-off"
        assert any("restarting in" in x for x in logs)
        new_tmp = os.path.dirname(get(os.environ["FAKE_SEEN"]).strip().splitlines()[-1].split("|")[0])
        assert new_tmp != tmp and os.path.isdir(new_tmp)

        # 3) stop() kills the child and removes the temp dir
        await tun.stop()
        assert not tun.status()["connected"]
        await asyncio.sleep(0.3)
        assert not pids(anchored), "stunnel processes left"
        assert not os.path.exists(new_tmp), "temp dir left after stop()"

        # 4) tls_socks "user:pa:ss" is split on the first colon only and sent as SOCKS credentials
        tun2 = tunnel.Tunnel(dict(CFG, tls_socks="bob:pa:ss"), lambda *a: None, bin=fake)
        tun2.start()
        assert await until(lambda: tun2.status()["connected"]), "second tunnel never came up"
        r, w = await tun2.open("example.net", 443)
        assert await asyncio.wait_for(r.read(100), 5) == b"hello example.net"
        w.close()
        assert get(os.environ["FAKE_CREDS"]).splitlines() == ["bob:pa:ss"]
        assert "pa:ss" not in get(os.environ["FAKE_CONF"])
        await tun2.stop()

        # 5) an IP as tls_host uses checkIP
        tun3 = tunnel.Tunnel(dict(CFG, tls_host="203.0.113.10:8443"), lambda *a: None, bin=fake)
        tun3.start()
        assert await until(lambda: tun3.status()["connected"]), "third tunnel never came up"
        conf = get(os.environ["FAKE_CONF"]).splitlines()
        assert "checkIP = 203.0.113.10" in conf and not any(x.startswith("checkHost") for x in conf)
        assert tun3.status()["host"] == "203.0.113.10"
        await tun3.stop()
    print("PASS")


asyncio.run(main())
