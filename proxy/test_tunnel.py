# proxy/test_tunnel.py
"""tunnel.py with a fake `ssh` (a small python script): ready detection, command line, restart with
back-off after the process dies, error text capture, down state, and a SOCKS5 session through the
forwarded port. Run: python3 test_tunnel.py
"""
import asyncio
import os
import socket
import stat
import sys
import tempfile
import textwrap

import tunnel

FAKE = textwrap.dedent('''\
    #!{py}
    # fake ssh: listens on the -L port like the real forward, speaks SOCKS5 (no auth) and echoes.
    # MODE file: "ok" = stay up, "die" = print an error and exit, "slow" = never open the port.
    import socket, sys, time, os, threading
    args = sys.argv[1:]
    open(os.environ["FAKE_ARGS"], "a").write(" ".join(args) + "\\n")
    mode = open(os.environ["FAKE_MODE"]).read().strip()
    if mode == "die":
        sys.stderr.write("Permission denied (publickey).\\n"); sys.exit(255)
    if mode == "slow":
        time.sleep(60)
    port = int(args[args.index("-L") + 1].split(":")[1])
    srv = socket.socket(); srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", port)); srv.listen(5)
    def serve(c):
        try:
            c.recv(3); c.sendall(b"\\x05\\x00")
            d = c.recv(262); c.sendall(b"\\x05\\x00\\x00\\x01\\x00\\x00\\x00\\x00\\x00\\x00")
            c.sendall(b"hello " + d[5:5 + d[4]])
        finally:
            c.close()
    while True:
        c, _ = srv.accept(); threading.Thread(target=serve, args=(c,), daemon=True).start()
''')

CFG = {"tls_host": "", "ssh_host": "ssh.example.com", "ssh_port": 2222, "ssh_user": "tun", "ssh_key": "/k/id", "ssh_socks": "127.0.0.1:1080",
       "ssh_known_hosts": "/k/kh", "ssh_keepalive": 15, "socks_user": "", "socks_pass": ""}


async def until(pred, secs=12):
    for _ in range(int(secs * 20)):
        if pred():
            return True
        await asyncio.sleep(0.05)
    return False


async def main():
    with tempfile.TemporaryDirectory() as d:
        fake = os.path.join(d, "ssh")
        with open(fake, "w") as f:
            f.write(FAKE.format(py=sys.executable))
        os.chmod(fake, os.stat(fake).st_mode | stat.S_IXUSR)
        os.environ["FAKE_ARGS"], os.environ["FAKE_MODE"] = os.path.join(d, "args"), os.path.join(d, "mode")
        open(os.environ["FAKE_MODE"], "w").write("ok")
        logs = []
        tun = tunnel.Tunnel(CFG, lambda *a: logs.append(" ".join(map(str, a))), bin=fake)

        # command line: mandatory host key checking, batch mode, forward to the far SOCKS address
        cmd = tunnel.ssh_command(CFG, 4242)
        joined = " ".join(cmd)
        for must in ("-N", "-L 127.0.0.1:4242:127.0.0.1:1080", "-p 2222", "-i /k/id", "tun@ssh.example.com", "BatchMode=yes",
                     "StrictHostKeyChecking=yes", "UserKnownHostsFile=/k/kh", "ExitOnForwardFailure=yes",
                     "ServerAliveInterval=15", "Compression=no", "IdentitiesOnly=yes"):
            assert must in joined, must
        assert "StrictHostKeyChecking=no" not in joined and "accept-new" not in joined

        # 1) comes up, SOCKS session works through the forwarded port
        assert tun.status()["connected"] is False
        try:
            await tun.open("example.org", 80)
            raise AssertionError("open() must fail while the tunnel is down")
        except OSError as e:
            assert "down" in str(e)
        tun.start()
        assert await until(lambda: tun.status()["connected"]), "tunnel never came up"
        r, w = await tun.open("example.org", 80)
        assert await asyncio.wait_for(r.read(100), 5) == b"hello example.org"
        w.close()

        # 2) the ssh process dies with an error -> down state, error text, restart counted, comes back
        open(os.environ["FAKE_MODE"], "w").write("die")
        pids = [int(p) for p in os.popen(f"pgrep -f '^{sys.executable} {fake}'").read().split()]
        assert pids, "fake ssh process not found"
        for p in pids:
            os.kill(p, 9)
        assert await until(lambda: not tun.status()["connected"]), "did not notice the dead ssh"
        assert await until(lambda: "Permission denied" in tun.status()["last_error"]), tun.status()
        assert tun.status()["restarts"] >= 1
        open(os.environ["FAKE_MODE"], "w").write("ok")
        assert await until(lambda: tun.status()["connected"], 40), "did not reconnect after back-off"
        r, w = await tun.open("example.org", 80)
        assert await asyncio.wait_for(r.read(100), 5) == b"hello example.org"
        w.close()
        assert tun.port is not None

        # 3) stop() kills the child
        await tun.stop()
        assert not tun.status()["connected"]
        await asyncio.sleep(0.3)
        left = os.popen(f"pgrep -f '^{sys.executable} {fake}' | wc -l").read().strip()
        assert left == "0", f"{left} ssh processes left"
        assert any("SSH tunnel up" in x for x in logs) and any("restarting" in x for x in logs)
    print("PASS")


asyncio.run(main())
