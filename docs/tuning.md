# Tuning

All settings are described in the [README](../README.md#configuration). This page says what to change when. Change one thing at a time and watch `/stats`.

## Decision table

| Symptom | Likely cause | What to change |
| --- | --- | --- |
| Verdict "upstream", one connection is capped at 10-20 Mbit/s | The hosting service limits a single connection or the satellite path is slow for one stream | Set `SOCKS` to a server in a cloud region with good congestion control (BBR). Compare up speed before and after. |
| Verdict "upstream", GAP events every few seconds | Line dropouts or satellite handovers | Increase `BUF_MB` so the queue covers longer outages. Use the monitor to see the pattern. |
| Verdict "buffer_low" while playing a high-bitrate file | The queue is shallow compared with the bitrate | Increase `BUF_MB`, and raise `RATE_MBIT` if up is limited by it. |
| Verdict "client" | Kodi reads slower than the proxy delivers | Not a network problem: check the Kodi device (Wi-Fi, CPU, decoding). Nothing to change in the proxy. |
| Up speed never exceeds a round number such as 150 | `RATE_MBIT` limit | Raise `RATE_MBIT` or set it to 0 (unlimited). |
| A service answers HTTP 429 or refuses connections only through the cloud upstream | It blocks datacentre addresses | Put its API host in `DIRECT_HOSTS` (for example `api.example.com`) so it connects from the home line, and keep its download hosts in the tunnel. |
| Line is saturated, other devices suffer | Read-ahead is too aggressive | Lower `RATE_MBIT` (for example 50). |
| `up` is far above `down` for a connection that nobody reads, RAM or line is wasted | Kodi opens extra connections (headers, index, seek probes) and leaves them idle | Keep `AHEAD_SEC` at its default (120): read-ahead then follows what the client really takes and an idle connection stays at `AHEAD_MIN_MB`. Set `AHEAD_SEC=0` only to get the old unlimited behaviour. |
| Many short connections after a seek, wasted MB high | Seek probes pre-read data | Keep `LAZY=true`. Raise `LAZY_MB` or `LAZY_SEC` if probes still unlock read-ahead. |
| Playback starts slowly after the seek | Lazy start waits before reading ahead | Lower `LAZY_SEC` or `LAZY_MB`. |
| New connections slow to open or refused, REJECT events "proxy full" | `MAX_CONN` reached and no slot freed within 10 s | Raise `MAX_CONN`, or find the client that opens many connections. |
| REJECT events for your own device | Client not in `ALLOW` | Add its network to `ALLOW`. |
| The SOCKS server must not be open to the internet | A public SOCKS port is scanned and can be abused | Bind the SOCKS server to `127.0.0.1` and set `SSH_HOST` (and the other `SSH_` settings) instead of `SOCKS`. Only the SSH port is then open. See [the SSH tunnel](../README.md#ssh-tunnel-to-the-socks-server). |
| Your home IP changes, so a firewall rule for the SOCKS port keeps breaking | The firewall allows one fixed source address | Use the SSH tunnel: authentication is the key, so no source IP rule is needed. |
| SOCKS password must not travel in clear text, and a key-based login is not wanted | Plain SOCKS5 sends user name and password unencrypted, a sniffer on the path sees them | Use the mutual-TLS tunnel: bind the SOCKS server to `127.0.0.1`, run stunnel in front of it and set `TLS_HOST`, `TLS_CERT`, `TLS_KEY` and `TLS_CA` instead of `SOCKS`. See [the TLS tunnel](../README.md#mutual-tls-tunnel-stunnel). |
| Tunnel state is "down" with a certificate error on `/stats` | Expired or wrong certificate, `TLS_CA` does not match the server, or `TLS_HOST` differs from the name in the server certificate | Check the dates with `openssl x509 -noout -dates -in client.crt`, re-issue with `tools/make-tls-certs.sh`, and connect with the exact name or IP that is in the certificate. |
| Disk fills up | Queue files, `BUF_MB` times active connections | Lower `BUF_MB` or `MAX_CONN`, or point `QDIR` to a bigger volume. |
| Proxy uses much CPU on a small NAS | Per-second sampling, high rate, slow CPU | Set `SYSINFO=false`, lower `RATE_MBIT`, or set `LOG_EVERY=0`. |
| Log is too noisy | `LOG_EVERY` is small | Raise `LOG_EVERY` or set 0. |

## Sizing the queue

The queue covers `BUF_MB * 8 / bitrate` seconds of video. Examples for 1024 MB:

| Bitrate | Seconds covered |
| --- | --- |
| 10 Mbit/s | about 820 |
| 40 Mbit/s | about 205 |
| 80 Mbit/s | about 100 |

The queue only fills as fast as the upstream delivers, so after a stall it needs time to fill again. A bigger queue does not help if the upstream is slower than the bitrate for longer than the queue lasts.

Queue files live on disk, so put `QDIR` on a volume with enough free space and, ideally, not on an SD card that you want to keep alive. On a device with an SD card and plenty of RAM set `QUEUE_MODE=ram` instead: the queue then never touches the disk. Set `BUF_MB` to the most you want to buffer for one connection (for example 3072) and `RAM_BUDGET_MB` to the total you can spare for all connections together (for example 9216 on a 16 GB device that has about 13 GB free); a Kodi seek opens several connections per film, so do not size memory as `BUF_MB` times the number of films. When the budget is used up the upstream read slows down, nothing is dropped. Keep a margin for the other services on the machine.

## Using a SOCKS exit

- Put the SOCKS server in a region close to the hosting service, with BBR congestion control.
- Use a user name and password (`SOCKS_USER`, `SOCKS_PASS` in the env file) and allow only your own public IP in the firewall of the server.
- Check on `/stats` that the up speed for a single connection is higher than without SOCKS. The effect depends on the hosting service and on your line; it may be small or none.

## Using the SSH tunnel

- The tunnel replaces `SOCKS`: use `SSH_HOST` with a SOCKS server that listens on `127.0.0.1` of the cloud machine. The two cannot be combined.
- Encryption and a TCP stream inside a TCP stream cost CPU. On a small NAS (2 cores) watch the CPU on `/stats` after you switch. The author measured about 2.7 times the CPU for an SSH library variant, which is why the system `ssh` client is used. Yours will differ.
- Keep `SSH_KEEPALIVE` at 15 or lower on a line with handovers such as Starlink: a dead tunnel is detected after 3 missed answers and then restarted.
- If new connections fail, look at the tunnel state and the last `ssh` error on `/stats`.

## Using the mutual-TLS tunnel

- The tunnel replaces `SOCKS` and `SSH_HOST`: use `TLS_HOST` with a SOCKS server that listens on `127.0.0.1` of the cloud machine and a stunnel in front of it. Only one of the three can be set.
- There is no password on the wire. `TLS_SOCKS` is only needed when the SOCKS server behind the tunnel asks for one.
- Like the SSH tunnel it is encryption plus TCP inside TCP. Watch the CPU on `/stats` after you switch. Observation from the author's setup (yours will differ): at about 100 Mbit/s `stunnel` used roughly 4 to 10 percent of one core, the `ssh` client about 17 percent.
- Certificates expire (2 years with `tools/make-tls-certs.sh`). Put the date in your calendar.
- If new connections fail, look at the tunnel kind, state and the last `stunnel` error on `/stats`.

## Choosing RATE_MBIT

Set it somewhat above the highest bitrate you play and below the capacity of your line. A value that is too low keeps the queue shallow after a stall; a value that is too high lets one stream take the whole line. The default is 150 Mbit/s.
