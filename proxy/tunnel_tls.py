# proxy/tunnel_tls.py
"""stunnel (client mode, mutual TLS) helpers for tunnel.py: config generator and SOCKS credentials.
The generated config holds only file paths and host names, never a password."""
import ipaddress
import os
import tempfile


def tls_host_part(tls_host):
    """Host part of 'host:port' (IPv6 brackets removed)."""
    return tls_host.rpartition(":")[0].strip("[]")


def socks_credentials(cfg):
    """(user, password) from 'user:password' (split on the first colon), ('', '') when unset."""
    user, _, password = cfg["tls_socks"].partition(":")
    return user, password


def stunnel_conf(cfg, port):
    host = tls_host_part(cfg["tls_host"])
    try:
        ipaddress.ip_address(host)
        check = f"checkIP = {host}"
    except ValueError:
        check = f"checkHost = {host}"
    return "\n".join([
        "foreground = yes", "", "[kodi-hilfer]", "client = yes", f"accept = 127.0.0.1:{port}",
        f"connect = {cfg['tls_host']}", f"cert = {cfg['tls_cert']}", f"key = {cfg['tls_key']}",
        f"CAfile = {cfg['tls_ca']}", "verifyChain = yes", check, "sslVersionMin = TLSv1.2",
        "TIMEOUTidle = 3600", ""])


def write_conf(cfg, port):
    """Write the config into a private temp dir (0700, file 0600); returns (dir, file path)."""
    d = tempfile.mkdtemp(prefix="kh-stunnel-")
    os.chmod(d, 0o700)
    path = os.path.join(d, "stunnel.conf")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(stunnel_conf(cfg, port))
    return d, path
