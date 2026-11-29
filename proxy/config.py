# proxy/config.py
"""All settings of kodi-hilfer in one place. Everything is optional.

Precedence for every setting: built-in default < environment variable < command line flag.
  python3 relay.py --port 3129 --buf-mb 512      (flags use dashes, lower case)
  PORT=3129 BUF_MB=512 python3 relay.py           (env uses upper case with underscores)
Booleans accept 1/0, true/false, yes/no, on/off. `python3 relay.py --help` lists all of them.
"""
import argparse
import os

# name, type, default, help. The env name is NAME.upper(), the flag is "--" + name.replace("_", "-").
SETTINGS = [
    ("port", int, 3128, "listen port"),
    ("bind", str, "", "listen address, empty = all interfaces"),
    ("allow", str, "192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,127.0.0.1/32",
     "comma separated client networks that may use the proxy"),
    ("ports", str, "*", "allowed target ports, comma separated, or * for all"),
    ("direct_hosts", str, "", "comma separated host names that connect straight from here, not through SOCKS or a tunnel: api.example.com, *.example.com (sub-domains only) or .example.com (the domain and its sub-domains)"),
    ("max_conn", int, 64, "max simultaneous connections"),
    ("socks", str, "", "host:port of an upstream SOCKS5 server, empty = connect directly"),
    ("socks_user", str, "", "SOCKS5 user name"),
    ("socks_pass", str, "", "SOCKS5 password (prefer the env var or --env-file, flags show up in ps)"),
    ("ssh_host", str, "", "reach the SOCKS server through an SSH tunnel to this host, empty = no tunnel"),
    ("ssh_port", int, 22, "SSH port of that host"),
    ("ssh_user", str, "", "SSH user name"),
    ("ssh_key", str, "", "path to the private key file (mounted read-only into the container)"),
    ("ssh_known_hosts", str, "", "path to a known_hosts file with the server key, required (no trust on first use)"),
    ("ssh_socks", str, "127.0.0.1:1080", "host:port of the SOCKS5 server as seen from the SSH host"),
    ("ssh_keepalive", int, 15, "SSH keepalive interval in seconds, a dead tunnel is dropped after 3 misses"),
    ("tls_host", str, "", "reach the SOCKS server through a mutual-TLS tunnel (stunnel) to host:port, empty = no TLS tunnel"),
    ("tls_cert", str, "", "client certificate file (PEM) for the TLS tunnel"),
    ("tls_key", str, "", "private key file (PEM) of that client certificate (mounted read-only into the container)"),
    ("tls_ca", str, "", "CA certificate file (PEM) that must have signed the server certificate, required"),
    ("tls_socks", str, "", "SOCKS user:password for the server behind the TLS tunnel, empty = the server needs none"),
    ("buf_mb", int, 1024, "queue size per connection in MB (on disk)"),
    ("qdir", str, "", "directory for the queue files, empty = system temp dir"),
    ("queue_mode", str, "disk", "disk = first 8 MB in RAM, the rest on disk; ram = everything in RAM, nothing is ever written to disk (BUF_MB is then RAM per connection)"),
    ("ram_budget_mb", int, 0, "ram mode: total RAM for the queues of ALL connections in MB, 0 = no shared limit (only BUF_MB per connection). When it is used up, new data waits, upstream reads slow down"),
    ("rate_mbit", float, 150.0, "read-ahead speed limit from upstream in Mbit/s, 0 = unlimited"),
    ("ahead_sec", float, 120.0, "read-ahead depth: how many seconds of what the client really takes (average of the last 15 s) may be read ahead of it, 0 = only BUF_MB limits it"),
    ("ahead_min_mb", int, 16, "read-ahead floor in MB: an idle or just opened connection may still read this much ahead"),
    ("lazy", bool, True, "lazy start: no read-ahead for short Kodi seek probes"),
    ("lazy_mb", int, 2, "lazy start: client must take this many MB ..."),
    ("lazy_sec", float, 3.0, "... and the connection must be this many seconds old"),
    ("stats", bool, True, "serve the live page /stats and /stats.json"),
    ("sysinfo", bool, True, "sample CPU and memory for the stats page"),
    ("ui_lang", str, "en", "language of the stats page and verdict texts: en or cs"),
    ("log_every", int, 5, "print a rate line per connection every N seconds, 0 = never"),
]
TRUE = {"1", "true", "yes", "on"}
FALSE = {"0", "false", "no", "off", ""}


def _conv(kind, raw):
    if kind is bool:
        low = str(raw).strip().lower()
        if low in TRUE:
            return True
        if low in FALSE:
            return False
        raise ValueError(f"not a boolean: {raw!r}")
    return kind(raw)


def load(argv=None, environ=None):
    """Return a dict with every setting. Raises SystemExit with a clear message on a bad value."""
    environ = os.environ if environ is None else environ
    ap = argparse.ArgumentParser(description="kodi-hilfer proxy", epilog=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    for name, kind, default, text in SETTINGS:
        shown = "on" if default is True else "off" if default is False else (default if default != "" else "-")
        ap.add_argument("--" + name.replace("_", "-"), dest=name, default=None, metavar=name.upper(),
                        help=f"{text} (default {shown}; env {name.upper()})")
    args = vars(ap.parse_args(argv))
    out = {}
    for name, kind, default, _ in SETTINGS:
        raw = args[name] if args[name] is not None else environ.get(name.upper())
        try:
            out[name] = default if raw is None else _conv(kind, raw)
        except ValueError as e:
            raise SystemExit(f"bad value for {name.upper()}: {e}") from e
    out["ports"] = None if out["ports"].strip() == "*" else {int(p) for p in out["ports"].split(",") if p.strip()}
    out["allow"] = [n.strip() for n in out["allow"].split(",") if n.strip()]
    out["direct_hosts"] = [p.strip().lower().rstrip(".") for p in out["direct_hosts"].split(",") if p.strip()]
    out["socks"] = out["socks"] or None
    if out["ssh_host"] and not (out["ssh_user"] and out["ssh_key"] and out["ssh_known_hosts"]):
        raise SystemExit("SSH_HOST needs SSH_USER, SSH_KEY and SSH_KNOWN_HOSTS")
    if out["ssh_host"] and out["socks"]:
        raise SystemExit("use either SOCKS (direct) or SSH_HOST (through a tunnel), not both")
    if out["tls_host"]:
        if not (out["tls_cert"] and out["tls_key"] and out["tls_ca"]):
            raise SystemExit("TLS_HOST needs TLS_CERT, TLS_KEY and TLS_CA")
        if ":" not in out["tls_host"]:
            raise SystemExit("TLS_HOST must look like host:port")
        if out["socks"] or out["ssh_host"]:
            raise SystemExit("use only one of SOCKS, SSH_HOST and TLS_HOST")
    if out["ui_lang"] not in ("en", "cs"):
        raise SystemExit(f"bad value for UI_LANG: {out['ui_lang']!r} (use en or cs)")
    if out["queue_mode"] not in ("disk", "ram"):
        raise SystemExit(f"bad value for QUEUE_MODE: {out['queue_mode']!r} (use disk or ram)")
    out["qdir"] = out["qdir"] or None
    out["bind"] = out["bind"] or None
    return out
