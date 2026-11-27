# proxy/tunnel.py
"""Optional SSH tunnel to the SOCKS server, using the system `ssh` client as a supervised child:
`ssh -N -L 127.0.0.1:<port>:<far socks>`. Every proxied connection opens a SOCKS5 session to that
local port, so the SOCKS server can listen on 127.0.0.1 on the far side and is never exposed.
The supervisor restarts ssh with a back-off when it dies. No Python dependency.
"""
import asyncio
import socket
import time

import socks5

BACKOFF = (1, 2, 5, 10, 30)
READY_TIMEOUT = 15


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
    def __init__(self, cfg, log, ssh_bin="ssh"):
        self.cfg, self.log, self.ssh_bin = cfg, log, ssh_bin
        self.port = None
        self.since = None
        self.restarts = 0
        self.last_error = ""
        self._task = None

    def status(self):
        return {"connected": self.port is not None and self.since is not None, "since": self.since,
                "restarts": self.restarts, "last_error": self.last_error, "host": self.cfg["ssh_host"]}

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

    async def _supervise(self):
        fails = 0
        while True:
            port = free_port()
            proc = await asyncio.create_subprocess_exec(
                *ssh_command(self.cfg, port, self.ssh_bin), stdin=asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
            err = asyncio.ensure_future(proc.stderr.read())   # ssh -N prints only errors, read after exit
            try:
                if await self._wait_ready(proc, port):
                    self.port, self.since, fails = port, time.time(), 0
                    self.log(f"SSH tunnel up: {self.cfg['ssh_user']}@{self.cfg['ssh_host']} (local port {port})")
                    await proc.wait()
                else:
                    _kill(proc)
                    await proc.wait()
            except asyncio.CancelledError:
                _kill(proc)
                await proc.wait()
                self.port = self.since = None
                raise
            text = (await err).decode("utf-8", "replace").strip().splitlines()
            self.last_error = (text[-1] if text else f"ssh exited with code {proc.returncode}")[:160]
            self.port = self.since = None
            self.restarts += 1
            wait = BACKOFF[min(fails, len(BACKOFF) - 1)]
            fails += 1
            self.log(f"SSH tunnel down ({self.last_error}); restarting in {wait} s")
            await asyncio.sleep(wait)

    async def open(self, host, port):
        """(reader, writer) to host:port as seen from the SOCKS server."""
        if self.port is None:
            raise OSError(f"ssh tunnel is down: {self.last_error or 'starting'}")
        return await socks5.open_via_socks(("127.0.0.1", self.port), host, port,
                                           self.cfg["socks_user"], self.cfg["socks_pass"])
