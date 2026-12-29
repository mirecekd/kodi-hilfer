# Architecture

This page explains how one connection flows through kodi-hilfer and how the verdicts on the stats page are decided. The code lives in `proxy/`; settings are defined in `proxy/config.py`.

## Modules

| File | Role |
| --- | --- |
| `relay.py` | Accepts clients, checks the allow list and the port list, parses the proxy request, opens the upstream connection, serves `/stats`. |
| `pipe.py` | One proxied connection: client, disk queue and upstream, with live statistics. |
| `diskq.py` | The per-connection queue: a small RAM head (8 MB) in front of a queue file on disk. |
| `socks5.py` | Minimal SOCKS5 client used when `SOCKS`, `SSH_HOST` or `TLS_HOST` is set. |
| `tunnel.py` | Starts and supervises the child process of the optional tunnel: `ssh` (SSH tunnel) or `stunnel` (mutual-TLS tunnel). |
| `state.py` | Live state shared with the stats page (open and closed connections, events). |
| `stats.py`, `page.html` | Verdict logic, `/stats.json` and the HTML page. |
| `names.py` | File name shown on the stats page: visible only for plain http, or carried over from an http redirect to an https connection to the same CDN domain. |
| `sysinfo.py` | CPU and memory sampling of the proxy and the host. |
| `config.py` | All settings (flag, environment variable, default). |

## How a connection flows

1. Kodi sends a proxy request: `CONNECT host:443` for HTTPS, or a plain `GET http://host/...` for HTTP. A plain `GET /stats` aimed at the proxy itself is answered with the stats page.
2. The client IP must be inside one of the `ALLOW` networks and the target port must be allowed by `PORTS`. Otherwise the proxy answers 403, logs a REJECT and adds an event. A connection over `MAX_CONN` waits up to 10 s for a free slot and is refused only if none frees up.
3. The proxy opens the upstream connection: directly, through the SOCKS5 server from `SOCKS`, or through the SSH tunnel (see below), in both SOCKS cases with `SOCKS_USER` and `SOCKS_PASS`.
4. For a CONNECT tunnel the proxy answers `200` and from then on only copies bytes. HTTPS content is never decrypted.
5. Four small tasks then run for the connection:
   - client to upstream: requests are forwarded as they are;
   - upstream to queue: data is read from the hosting service and written into the disk queue;
   - queue to client: data is delivered to Kodi at the speed Kodi reads;
   - sampler: once per second it records the upstream speed, the client speed and the queue size (used by the graphs and the log lines).
6. When the client closes, everything is cancelled, the queue file is removed and the connection moves to the list of closed connections.

## The queue

The queue is a file in `QDIR` (the system temp dir if empty) with a fixed capacity of `BUF_MB`. The upstream side writes into it, the client side reads from it. When the queue is full the upstream read waits, so the proxy never reads more than `BUF_MB` ahead of the player. When the line stalls, the player drains the queue instead of stalling.

Read-ahead is limited to `RATE_MBIT` (0 = unlimited). This keeps one stream from taking the whole line.

## SSH tunnel

With `SSH_HOST` set, the SOCKS5 server is not reached over the internet but through an SSH tunnel, so it can listen on `127.0.0.1` of the cloud machine only.

```text
Kodi -> proxy ==ssh==> sshd -> SOCKS5 server on 127.0.0.1 -> hosting service
```

The tunnel supervisor (`tunnel.py`) runs the system `ssh` client as a child process:

- Command: `ssh -N -L 127.0.0.1:<random free port>:<SSH_SOCKS>` with `BatchMode`, `IdentitiesOnly`, `StrictHostKeyChecking=yes`, `UserKnownHostsFile=<SSH_KNOWN_HOSTS>`, `ExitOnForwardFailure`, `ServerAliveInterval=<SSH_KEEPALIVE>` and compression off.
- Supervision: when the process exits, it is restarted with a back-off of 1, 2, 5, 10 and 30 seconds. The state of the tunnel and the last `ssh` error are shown on the stats page.
- Use: every proxied connection opens its own SOCKS5 session (with `SOCKS_USER` and `SOCKS_PASS`) to the local forwarded port. While the tunnel is down, new connections fail until it is back.
- Host key: checking is mandatory, the known_hosts file comes from the user.

The Docker image contains `openssh-client`; the proxy has no Python dependency for this. Setup steps are in the [README](../README.md#ssh-tunnel-to-the-socks-server).

## Mutual-TLS tunnel

With `TLS_HOST` set, the SOCKS5 server is reached through a mutual-TLS tunnel made by `stunnel`. Both sides present a certificate signed by the same private CA, so no password crosses the wire and only holders of a client certificate can connect. The SOCKS5 server listens on `127.0.0.1` of the cloud machine only.

```text
Kodi -> proxy ==TLS==> stunnel (server) -> SOCKS5 server on 127.0.0.1 -> hosting service
```

`tunnel.py` supervises it the same way as the SSH tunnel:

- Command: `stunnel` in the foreground with a generated configuration file in a private temporary directory (mode 0600, removed on exit). It listens on `127.0.0.1:<random free port>` in client mode and connects to `TLS_HOST` with `TLS_CERT`, `TLS_KEY` and `CAfile = TLS_CA`. The server certificate must verify against that CA and must match the host name or IP of `TLS_HOST`. The minimum protocol is TLS 1.2.
- Supervision: restart with a back-off of 1, 2, 5, 10 and 30 seconds. The tunnel kind (`ssh` or `tls`), its state and the last `stunnel` error are shown on the stats page.
- Use: every proxied connection opens its own SOCKS5 session to the local port, with `TLS_SOCKS` (`user:password`) when it is set and without authentication otherwise.

The Docker image contains `stunnel`. Only one of `SOCKS`, `SSH_HOST` and `TLS_HOST` can be set. Setup steps, including `tools/make-tls-certs.sh` for the certificates, are in the [README](../README.md#mutual-tls-tunnel-stunnel).

The three ways to reach the SOCKS server compared:

```text
direct:  Kodi -> proxy ------ SOCKS5, password in clear text -----> SOCKS5 server (public port)
ssh:     Kodi -> proxy ==ssh==> sshd -> SOCKS5 server on 127.0.0.1
tls:     Kodi -> proxy ==TLS==> stunnel (server) -> SOCKS5 server on 127.0.0.1
```

## Lazy start

A Kodi seek opens dozens of short probe connections (headers, index) that read 1-2 MB each and leave. Pre-reading 100 MB or more for each of them wastes the line and delays the real stream.

While a connection is lazy, the upstream is read only as fast as the client takes data, never more than 2 MB beyond what the client has taken. A connection leaves lazy mode when both conditions are true:

- the client has taken at least `LAZY_MB` megabytes, and
- the connection is at least `LAZY_SEC` seconds old.

Both are needed: the kernel send buffer hides how much a client really took, and seek probes live about 2 seconds or less. After that, read-ahead runs at `RATE_MBIT` into the queue. With `LAZY=false` every connection reads ahead from the start.

## Events

The stats page keeps the last events (OPEN, CLOSE, GAP, EMPTY, REJECT, ERROR):

- GAP: the upstream was silent for more than 1 second after the first megabyte. The source or the path stalled.
- EMPTY: the client caught up with the queue after it had been at least 5 MB full. This is when playback stutters.
- REJECT: a client or port was refused.

## Verdict rules

The numbers below are the constants at the top of `proxy/stats.py`. Speeds are averages over the last 5 one-second samples; "up" is the speed from the hosting service into the queue, "down" is the speed from the queue to Kodi.

Per connection, checked in this order:

| Order | Condition | State |
| --- | --- | --- |
| 1 | down < 0.5 Mbit/s (`PLAY_MBIT`) | `lazy` if the connection is still lazy, else `idle` (nobody is reading) |
| 2 | queue at least 90 % full (`CLIENT_FILL_PCT`) and down < 0.5 x up (`CLIENT_SLOW_RATIO`) | `client` (Kodi reads slowly, the network is not the problem) |
| 3 | buffered time >= 30 s (`BUFFER_OK_S`) | `ok` |
| 4 | buffered time >= 5 s (`BUFFER_LOW_S`) | `buffer_low` |
| 5 | a GAP in the last 60 s (`GAP_WINDOW_S`), or up <= 1.1 x down (`UPSTREAM_RATIO`) | `upstream` (source or path cannot keep up) |
| 6 | otherwise | `buffer_low` |

Buffered time is the queue size divided by the current down rate, so it means "seconds of video that are waiting in the queue".

The overall verdict is the worst state among the connections that are being played, with the ranking `ok` < `client` < `buffer_low` < `upstream`. If no connection is being played, the verdict is "no playback". `lazy` and `idle` connections do not count.

Closed connections that lived shorter than 3 seconds (`SHORT_CONN_S`) are marked as short; these are the seek probes. The totals show how many megabytes were read from upstream, how many were delivered, and how many were wasted (read but never delivered).

The verdict texts and page labels are English by default. Set `UI_LANG=cs` (or open `/stats?lang=cs`) for Czech. Log lines and the event list are always English.
