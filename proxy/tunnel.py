# proxy/tunnel.py
"""Optional tunnel to the SOCKS server, using a supervised system child that listens on 127.0.0.1:
`ssh -N -L 127.0.0.1:<port>:<far socks>` (kind "ssh") or `stunnel <conf>` with mutual TLS (kind "tls",
config in tunnel_tls.py). Every proxied connection opens a SOCKS5 session to that local port, so the
SOCKS server can listen on 127.0.0.1 on the far side and is never exposed.
The supervisor restarts the child with a back-off when it dies. No Python dependency.
"""
import asyncio
import re
import shutil
import socket
import time

import socks5
import tunnel_tls

BACKOFF = (1, 2, 5, 10, 30)
READY_TIMEOUT = 15
STUNNEL_STAMP = re.compile(r"^\d{4}\.\d\d\.\d\d \d\d:\d\d:\d\d (LOG\d\[[^\]]*\]: )?")


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def ssh_command(cfg, port, ssh_bin="ssh"):
    return [ssh_bin, "-N", "-L", f"127.0.0.1:{port}:{cfg['ssh_socks']}",
            "-p", str(cfg["ssh_port"]), "-i", cfg["ssh_key"], f"{cfg['ssh_user']}@{cfg['ssh_host']}",
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "StrictHostKeyChecking=yes",
            "-o", f"UserKnownHostsFile={cfg['ssh_known_hosts']}", "-o", "ExitOnForwardFailure=yes",
            "-o", f"ServerAliveInterval={cfg['ssh_keepalive']}", "-o", "ServerAliveCountMax=3",
            "-o", "ConnectTimeout=10", "-o", "Compression=no", "-o", "LogLevel=ERROR"]


def _kill(proc):
    """Kill a child that may already be gone."""
    try:
        proc.kill()
    except ProcessLookupError:
        pass


class Tunnel:
    def __init__(self, cfg, log, bin=None):
        self.cfg, self.log = cfg, log
        self.kind = "tls" if cfg["tls_host"] else "ssh"
        self.bin = bin or ("stunnel" if self.kind == "tls" else "ssh")
        self.host = tunnel_tls.tls_host_part(cfg["tls_host"]) if self.kind == "tls" else cfg["ssh_host"]
        self.port = None
        self.since = None
        self.restarts = 0
        self.last_error = ""
        self._last_line = ""
        self._task = None

    def status(self):
        return {"connected": self.port is not None and self.since is not None, "since": self.since,
                "restarts": self.restarts, "last_error": self.last_error, "host": self.host, "kind": self.kind}

    def start(self):
        self._task = asyncio.ensure_future(self._supervise())

    async def stop(self):
        if self._task:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)

    async def _wait_ready(self, proc, port):
        end = time.monotonic() + READY_TIMEOUT
        while time.monotonic() < end:
            if proc.returncode is not None:
                return False
            try:
                _, w = await asyncio.open_connection("127.0.0.1", port)
                w.close()
                return True
            except OSError:
                await asyncio.sleep(0.2)
        return False

    async def _drain(self, stream):
        """Keep the last stderr line; reading continuously stops a chatty stunnel from filling the pipe."""
        while line := await stream.readline():
            text = STUNNEL_STAMP.sub("", line.decode("utf-8", "replace").strip())
            if text:
                self._last_line = text

    async def _supervise(self):
        fails = 0
        while True:
            port = free_port()
            tmp = None
            try:
                if self.kind == "tls":
                    tmp, conf = tunnel_tls.write_conf(self.cfg, port)
                    argv = [self.bin, conf]
                else:
                    argv = ssh_command(self.cfg, port, self.bin)
                self._last_line = ""
                proc = await asyncio.create_subprocess_exec(
                    *argv, stdin=asyncio.subprocess.DEVNULL,
                    stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
                err = asyncio.ensure_future(self._drain(proc.stderr))
                try:
                    if await self._wait_ready(proc, port):
                        self.port, self.since, fails = port, time.time(), 0
                        self.log(self._up_message(port))
                        await proc.wait()
                    else:
                        _kill(proc)
                        await proc.wait()
                except asyncio.CancelledError:
                    _kill(proc)
                    await proc.wait()
                    self.port = self.since = None
                    raise
                await asyncio.gather(err, return_exceptions=True)
            finally:
                if tmp:
                    shutil.rmtree(tmp, ignore_errors=True)
            self.last_error = (self._last_line or f"{self.bin} exited with code {proc.returncode}")[:160]
            self.port = self.since = None
            self.restarts += 1
            wait = BACKOFF[min(fails, len(BACKOFF) - 1)]
            fails += 1
            self.log(f"{self.kind.upper()} tunnel down ({self.last_error}); restarting in {wait} s")
            await asyncio.sleep(wait)

    def _up_message(self, port):
        who = self.host if self.kind == "tls" else f"{self.cfg['ssh_user']}@{self.cfg['ssh_host']}"
        return f"{self.kind.upper()} tunnel up: {who} (local port {port})"

    async def open(self, host, port):
        """(reader, writer) to host:port as seen from the SOCKS server."""
        if self.port is None:
            raise OSError(f"{self.kind} tunnel is down: {self.last_error or 'starting'}")
        if self.kind == "tls":
            user, password = tunnel_tls.socks_credentials(self.cfg)
        else:
            user, password = self.cfg["socks_user"], self.cfg["socks_pass"]
        return await socks5.open_via_socks(("127.0.0.1", self.port), host, port, user, password)
