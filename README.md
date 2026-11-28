# kodi-hilfer

A small Kodi-friendly HTTP/CONNECT proxy with a deep disk queue, an optional SOCKS5 exit and a live stats page, for streaming over a flaky line such as Starlink.

<div align="center">

[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/mirecekd) [!["PayPal.me"](https://www.paypalobjects.com/en_US/i/btn/btn_donateCC_LG.gif)](https://www.paypal.com/donate/?business=LJ5ZF7Q9KMTRW&no_recurring=0&currency_code=USD)

</div>

## What it does

Kodi on a Starlink line stalled now and then. kodi-hilfer has two parts:

1. `proxy/` is a small HTTP/CONNECT proxy for a NAS or any always-on box on your LAN. You point Kodi's own proxy setting at it. It then:
   - reads the video from the hosting service into a deep per-connection queue on disk (default 1 GB), so short line dropouts never reach the player;
   - can send the upstream traffic through a SOCKS5 server in a cloud region (a server with BBR congestion control often gets far more than a single stream over the satellite path);
   - reads ahead lazily, so the short probe connections Kodi opens when you seek do not waste bandwidth;
   - serves a live page `/stats` with a verdict (source problem, client problem, buffer low, ok), per-connection graphs, CPU and memory of the proxy and the host, and an event list.
2. `monitor/` is a constant-rate iperf3 plus ping stability monitor that records how the line behaves over time.

Observations from the author's setup (yours will differ):

- One file host limited a single connection to roughly 10-20 Mbit/s, while the same file through the cloud SOCKS exit gave 150+ Mbit/s.
- Starlink satellite handovers every 15 s show up as loss bursts.
- A Kodi seek opens dozens of short connections that read 1-2 MB each.

## Architecture

```text
+------+  HTTP proxy   +-----------------+  optional   +--------------+      +---------+
| Kodi | ------------> |   kodi-hilfer   | ----------> | SOCKS5 server| ---> | hosting |
+------+  (LAN :3128)  | disk queue per  |   (cloud)   | (BBR)        |      | service |
                       | connection      |             +--------------+      +---------+
                       |                 | ---- direct, if no SOCKS is set ---->  |
                       +-----------------+
                          |
                          +--> /stats (live page and JSON)
```

Each connection has its own queue file. The upstream side fills the queue as fast as allowed (`RATE_MBIT`), the Kodi side drains it at the speed the player wants. If the line stalls, Kodi keeps reading from the queue. See [docs/architecture.md](docs/architecture.md) for the details.

## Quick start

You need Docker on a machine that is always on and that Kodi can reach, for example a NAS.

### docker run

Prebuilt images for linux/amd64 and linux/arm64 are published to the GitHub container registry. Replace `OWNER` with the owner of this repository, or build the image yourself with `docker build -t kodi-hilfer ./proxy`.

```bash
cp .env.example .env
chmod 600 .env
mkdir -p queue && chown 65534 queue

docker run -d --name kodi-hilfer --restart unless-stopped \
  --env-file .env -e QDIR=/q \
  -v "$PWD/queue:/q" \
  -p 3128:3128 \
  ghcr.io/mirecekd/kodi-hilfer:latest
```

The container runs as user `nobody` (uid 65534), so the queue directory must be writable by it.

### docker-compose

```bash
cp .env.example .env
chmod 600 .env
mkdir -p queue && chown 65534 queue
docker compose up -d --build
docker compose logs -f
```

The compose file maps port 3128 and mounts `./queue` as `/q`. If you prefer host networking, replace `ports:` with `network_mode: host`.

### Without Docker

```bash
cd proxy
python3 relay.py --port 3128 --buf-mb 512
```

Python 3.12 or newer is needed. There are no third-party dependencies. `python3 relay.py --help` lists every setting.

## Kodi setup

1. Open Settings > System > Internet access.
2. Enable "Use proxy server".
3. Set the proxy type to HTTP.
4. Set the server to the address of the box running kodi-hilfer (for example `192.168.1.10`) and the port to `3128`.
5. Leave user name and password empty.

Open `http://192.168.1.10:3128/stats` in a browser while a video plays to see what the proxy sees.

## Configuration

Every setting is optional. The precedence is: built-in default, then environment variable, then command line flag. The environment variable is the flag name in upper case with underscores; the flag is the name in lower case with dashes. Booleans accept 1/0, true/false, yes/no, on/off. The single source of truth is `proxy/config.py`.

| Flag | Env | Default | Meaning |
| --- | --- | --- | --- |
| `--port` | `PORT` | `3128` | Listen port. |
| `--bind` | `BIND` | empty (all interfaces) | Listen address. |
| `--allow` | `ALLOW` | `192.168.0.0/16,10.0.0.0/8,172.16.0.0/12,127.0.0.1/32` | Comma separated client networks that may use the proxy. |
| `--ports` | `PORTS` | `*` (all) | Allowed target ports, comma separated, or `*` for all. |
| `--max-conn` | `MAX_CONN` | `64` | Maximum simultaneous connections. |
| `--socks` | `SOCKS` | empty (direct) | `host:port` of an upstream SOCKS5 server. |
| `--socks-user` | `SOCKS_USER` | empty | SOCKS5 user name. |
| `--socks-pass` | `SOCKS_PASS` | empty | SOCKS5 password. Use the env var or an env file; flags show up in `ps`. |
| `--ssh-host` | `SSH_HOST` | empty (no tunnel) | Reach the SOCKS server through an SSH tunnel to this host. Cannot be combined with `SOCKS`. Needs `SSH_USER`, `SSH_KEY` and `SSH_KNOWN_HOSTS`. |
| `--ssh-port` | `SSH_PORT` | `22` | SSH port of that host. |
| `--ssh-user` | `SSH_USER` | empty | SSH user name. |
| `--ssh-key` | `SSH_KEY` | empty | Path to the private key file (mounted read-only into the container). |
| `--ssh-known-hosts` | `SSH_KNOWN_HOSTS` | empty | Path to a known_hosts file with the server key. Required, there is no trust on first use. |
| `--ssh-socks` | `SSH_SOCKS` | `127.0.0.1:1080` | `host:port` of the SOCKS5 server as seen from the SSH host. |
| `--ssh-keepalive` | `SSH_KEEPALIVE` | `15` | SSH keepalive interval in seconds. A dead tunnel is dropped after 3 missed answers. |
| `--tls-host` | `TLS_HOST` | empty (no TLS tunnel) | Reach the SOCKS server through a mutual-TLS tunnel (stunnel) to `host:port`. Cannot be combined with `SOCKS` or `SSH_HOST`. Needs `TLS_CERT`, `TLS_KEY` and `TLS_CA`. |
| `--tls-cert` | `TLS_CERT` | empty | Client certificate file (PEM) for the TLS tunnel. |
| `--tls-key` | `TLS_KEY` | empty | Private key file (PEM) of that client certificate (mounted read-only into the container). |
| `--tls-ca` | `TLS_CA` | empty | CA certificate file (PEM) that must have signed the server certificate. Required. |
| `--tls-socks` | `TLS_SOCKS` | empty (no authentication) | SOCKS `user:password` for the server behind the TLS tunnel. Empty means the server needs none. |
| `--buf-mb` | `BUF_MB` | `1024` | Queue size per connection in MB, stored on disk. |
| `--qdir` | `QDIR` | empty (system temp dir) | Directory for the queue files. |
| `--queue-mode` | `QUEUE_MODE` | `disk` | `disk`: the first 8 MB of each queue stay in RAM, the rest goes to disk. `ram`: the whole queue stays in RAM and nothing is ever written to disk; `BUF_MB` is then RAM per connection and a full queue slows the upstream read down instead of spilling. |
| `--ram-budget-mb` | `RAM_BUDGET_MB` | `0` | `ram` mode only: total RAM in MB shared by the queues of all connections, `0` = no shared limit. When it is used up, new data waits and the upstream read slows down, no connection is dropped. A Kodi seek can open several connections per film, so this is the safe way to size memory instead of multiplying `BUF_MB` by `MAX_CONN`. |
| `--rate-mbit` | `RATE_MBIT` | `150.0` | Read-ahead speed limit from upstream in Mbit/s, 0 = unlimited. |
| `--ahead-sec` | `AHEAD_SEC` | `120.0` | Read-ahead depth in seconds of what the client really takes (average of the last 15 s). A player that takes 40 Mbit/s may be read about 600 MB ahead; a connection nobody reads is held at the floor below instead of filling `BUF_MB`. `0` = no such limit, only `BUF_MB` applies. |
| `--ahead-min-mb` | `AHEAD_MIN_MB` | `16` | Read-ahead floor in MB: an idle or just opened connection may still read this much ahead of the client. |
| `--lazy` | `LAZY` | `true` | Lazy start: no read-ahead for short Kodi seek probes. |
| `--lazy-mb` | `LAZY_MB` | `2` | Lazy start: the client must take this many MB ... |
| `--lazy-sec` | `LAZY_SEC` | `3.0` | ... and the connection must be this many seconds old. |
| `--stats` | `STATS` | `true` | Serve the live page `/stats` and `/stats.json`. |
| `--sysinfo` | `SYSINFO` | `true` | Sample CPU and memory for the stats page. |
| `--ui-lang` | `UI_LANG` | `en` | Language of the stats page and verdict texts: `en` or `cs`. The page also accepts `?lang=cs` or `?lang=en` in its URL. |
| `--log-every` | `LOG_EVERY` | `5` | Print a rate line per connection every N seconds, 0 = never. |

Notes:

- The queue is per connection. With `BUF_MB=1024` and 64 connections the disk could in theory hold 64 GB; in practice only the one or two streams that Kodi really plays fill up.
- The default `ALLOW` list covers all private IPv4 ranges. Narrow it to your own LAN.
- See [docs/tuning.md](docs/tuning.md) for what to change when.

## SSH tunnel to the SOCKS server

By default the proxy talks to the SOCKS server over the open internet, so the SOCKS port must be reachable from your home and is a target for scanners. With the optional SSH tunnel the SOCKS server listens on `127.0.0.1` of the cloud machine only. The proxy reaches it through an SSH connection, and only the SSH port has to be open to the internet. The tunnel also does not care when your home IP changes.

```text
+------+  HTTP proxy   +-----------------+   ssh -L    +-------+  127.0.0.1  +---------------+      +---------+
| Kodi | ------------> |   kodi-hilfer   | ==========> | sshd  | ----------> | SOCKS5 server | ---> | hosting |
+------+  (LAN :3128)  | disk queue per  |  (TCP :22)  +-------+  :1080 only | (BBR)         |      | service |
                       | connection      |                                   +---------------+      +---------+
                       +-----------------+
```

### How it works

- The proxy starts the system `ssh` client as a child process: `ssh -N -L 127.0.0.1:<random free port>:<SSH_SOCKS>` with `BatchMode`, `IdentitiesOnly`, `StrictHostKeyChecking=yes`, `UserKnownHostsFile=<SSH_KNOWN_HOSTS>`, `ExitOnForwardFailure`, `ServerAliveInterval=<SSH_KEEPALIVE>` and compression off.
- The proxy supervises that process. When it dies, it is started again with a back-off of 1, 2, 5, 10 and 30 seconds.
- Every proxied connection opens its own SOCKS5 session (`SOCKS_USER`, `SOCKS_PASS`) to the local forwarded port. The SOCKS server on the far side can therefore listen on `127.0.0.1` only and is never exposed.
- The Docker image contains `openssh-client`. There is no Python dependency. Without Docker you need the `ssh` command on the `PATH`.
- `SSH_HOST` and `SOCKS` cannot be used together; the proxy refuses to start. `SSH_HOST` also needs `SSH_USER`, `SSH_KEY` and `SSH_KNOWN_HOSTS`.

### Server side

Use a dedicated unprivileged account, for example `kodi-tunnel`. Its shell may be `nologin`, because only port forwarding is used.

1. On the proxy host, generate a key pair without a passphrase (the proxy cannot type one):

   ```bash
   ssh-keygen -t ed25519 -N '' -C kodi-hilfer-tunnel -f id_ed25519
   ```

2. In `~kodi-tunnel/.ssh/authorized_keys` put exactly one line with the public key. The options allow nothing but a forward to the SOCKS port:

   ```text
   restrict,port-forwarding,permitopen="127.0.0.1:1080",no-pty ssh-ed25519 AAAA... kodi-hilfer-tunnel
   ```

3. Run a SOCKS server, for example dante, bound to the loopback address only, with user name authentication. A sketch of the relevant parts of its configuration:

   ```text
   internal: 127.0.0.1 port = 1080
   socksmethod: username

   client pass {
       from: 127.0.0.1/32 to: 0.0.0.0/0
   }
   socks block {
       from: 0.0.0.0/0 to: 10.0.0.0/8
   }
   socks block {
       from: 0.0.0.0/0 to: 172.16.0.0/12
   }
   socks block {
       from: 0.0.0.0/0 to: 192.168.0.0/16
   }
   socks pass {
       from: 127.0.0.1/32 to: 0.0.0.0/0
   }
   ```

   The block rules come first so that nobody can use the proxy to reach private ranges behind the cloud machine. Adapt the syntax to the SOCKS server you use.

4. In `sshd_config` allow key authentication only (`PasswordAuthentication no`). Only port 22 has to be reachable from the internet. The cloud firewall needs no rule for the SOCKS port.

### Host key and key file

Host key checking is mandatory and there is no trust on first use. You must give the proxy a `known_hosts` file that contains the key of your server. Build it from the server's own key, run on the server:

```bash
echo "ssh.example.com $(cat /etc/ssh/ssh_host_ed25519_key.pub | cut -d' ' -f1,2)" > known_hosts
```

Alternatively, run `ssh-keyscan -t ed25519 ssh.example.com` from anywhere and compare the fingerprint with the one on the server (`ssh-keygen -lf /etc/ssh/ssh_host_ed25519_key.pub`) over a channel you trust before you use the result. For a port other than 22 the entry has the form `[ssh.example.com]:2222 ssh-ed25519 AAAA...`.

The container runs as user `nobody` (uid 65534), and `ssh` refuses a private key that others can read. The key file must therefore be owned by uid 65534 with mode 0400:

```bash
install -d /srv/kodi-hilfer/ssh
install -o 65534 -g 65534 -m 0400 id_ed25519 /srv/kodi-hilfer/ssh/id_ed25519
install -o 65534 -g 65534 -m 0444 known_hosts /srv/kodi-hilfer/ssh/known_hosts
```

### Run it

Mount the directory read-only and point the settings at it. In `.env`:

```text
SSH_HOST=ssh.example.com
SSH_USER=kodi-tunnel
SSH_KEY=/ssh/id_ed25519
SSH_KNOWN_HOSTS=/ssh/known_hosts
SOCKS_USER=kodi
SOCKS_PASS=change-me
```

Then add `-v /srv/kodi-hilfer/ssh:/ssh:ro` to `docker run`, or enable the commented volume line in `docker-compose.yml`. Leave `SOCKS` empty: it is the setting for a direct connection to a SOCKS server and cannot be combined with `SSH_HOST`.

### Cost and limits

Observations from the author's setup (yours will differ):

- An earlier variant with a Python SSH library (asyncssh) used about 2.7 times the CPU and reached 59-105 Mbit/s, against 101-121 Mbit/s for plain SOCKS on the same Raspberry Pi 5. This is why the proxy uses the system `ssh` client.
- On a small NAS (2 cores) the CPU is the thing to watch; the stats page shows it.

Limits:

- TCP inside TCP: a loss burst on the line can be amplified, because the tunnel and the stream inside it both retransmit.
- While the tunnel is dead, new connections fail until it is back. The stats page shows the state of the tunnel and the last `ssh` error.

## Mutual-TLS tunnel (stunnel)

The plain SOCKS5 user name and password travel in clear text, so anyone who can sniff the path between your home and the cloud machine sees them. The SSH tunnel fixes that with a key. Mutual TLS is the other way: the proxy and the server both present a certificate signed by your own private CA. There is no password on the wire to steal, and only holders of a client certificate can even connect to the port. The proxy runs `stunnel` in client mode; on the cloud machine another `stunnel` terminates TLS and hands the stream to a SOCKS server that listens on `127.0.0.1` only.

```text
+------+  HTTP proxy   +-----------------+    TLS     +----------------+  127.0.0.1  +---------------+      +---------+
| Kodi | ------------> |   kodi-hilfer   | =========> | stunnel        | ----------> | SOCKS5 server | ---> | hosting |
+------+  (LAN :3128)  | disk queue per  | (TCP :port)| (server, mTLS) |  :1080 only | (BBR)         |      | service |
                       | connection      |            +----------------+             +---------------+      +---------+
                       +-----------------+
```

### Certificates

`tools/make-tls-certs.sh` creates a private CA, a server certificate and a client certificate with `openssl`. Run it on a trusted machine and never inside a git work tree (the script refuses to):

```bash
tools/make-tls-certs.sh ~/kodi-hilfer-pki tls.example.com kodi-proxy
```

The arguments are the output directory, the name or IP address the proxy connects to (it goes into the certificate as subject alternative name) and, optionally, the name of the client certificate (default `kodi-proxy`). The script never overwrites an existing `ca.key`. Keys are EC prime256v1 without a passphrase, mode 0600; the CA is valid for 10 years, the server and client certificates for 2 years. Distribute the files like this:

| Side | Files | Used as |
| --- | --- | --- |
| Client (kodi-hilfer) | `client.crt`, `client.key`, `ca.crt` | `TLS_CERT`, `TLS_KEY`, `TLS_CA` |
| Server (stunnel) | `server.crt`, `server.key`, `ca.crt` | `cert`, `key`, `CAfile` (the CA verifies the clients) |
| Offline | `ca.key` | Only to issue new certificates. Never copy it to a server. |

### Server side

1. Run a SOCKS server bound to `127.0.0.1` only, for example port 1080 (see the dante sketch in the SSH section). With the TLS tunnel the SOCKS password is optional: the certificate already decides who can connect.

2. Install `stunnel` and create `/etc/stunnel/kodi-hilfer.conf` (use your own port instead of 8443):

   ```text
   [kodi-hilfer]
   accept = 0.0.0.0:8443
   connect = 127.0.0.1:1080
   cert = /etc/stunnel/server.crt
   key = /etc/stunnel/server.key
   CAfile = /etc/stunnel/ca.crt
   verifyChain = yes
   requireCert = yes
   sslVersionMin = TLSv1.2
   ```

   `requireCert = yes` together with `verifyChain = yes` makes stunnel drop every client that has no certificate signed by your CA. Keep `server.key` readable by the stunnel user only.

3. In the cloud firewall open only the TLS port, restricted to the address block of your internet provider. The SOCKS port needs no rule because it listens on loopback.

### Client side

Put `client.crt`, `client.key` and `ca.crt` into one directory, for example `/srv/kodi-hilfer/tls`. The container runs as user `nobody` (uid 65534), so the key file must be owned by uid 65534 with mode 0400 and the directory must be 0711:

```bash
install -d -m 0711 /srv/kodi-hilfer/tls
install -o 65534 -g 65534 -m 0400 client.key /srv/kodi-hilfer/tls/client.key
install -o 65534 -g 65534 -m 0444 client.crt /srv/kodi-hilfer/tls/client.crt
install -o 65534 -g 65534 -m 0444 ca.crt /srv/kodi-hilfer/tls/ca.crt
```

Then start the proxy with the volume mounted read-only (the other options are the same as in [Quick start](#quick-start)):

```bash
docker run -d --name kodi-hilfer --restart unless-stopped \
  --env-file .env -e QDIR=/q \
  -v "$PWD/queue:/q" \
  -v /srv/kodi-hilfer/tls:/tls:ro \
  -e TLS_HOST=tls.example.com:8443 \
  -e TLS_CERT=/tls/client.crt \
  -e TLS_KEY=/tls/client.key \
  -e TLS_CA=/tls/ca.crt \
  -p 3128:3128 \
  ghcr.io/mirecekd/kodi-hilfer:latest
```

`TLS_SOCKS=user:password` is optional; set it only when the SOCKS server behind the tunnel asks for a password. Leave `SOCKS` and `SSH_HOST` empty: only one of `SOCKS`, `SSH_HOST` and `TLS_HOST` can be set. The same variables can go into `.env`, and `docker-compose.yml` has matching commented lines. The Docker image contains `stunnel`; without Docker you need the `stunnel` command on the `PATH`.

### Limits

- A stolen client key works until you revoke it. Revoking means removing the trust on the server: put a new CA on the server (re-issue the CA and all certificates) and restart stunnel. There is no revocation list in this setup.
- Certificates expire. Write the expiry date (2 years after creation) into your calendar; an expired certificate stops the tunnel until you replace the files.
- The server certificate is verified against `TLS_CA` and the host name or IP in `TLS_HOST`. If you connect to a different name than the one in the certificate, the handshake fails.
- Like the SSH tunnel it is TCP inside TCP, and while the tunnel is down new connections fail until it is back. The stats page shows the tunnel kind, its state and the last `stunnel` error.

### The three modes compared

| Mode | Setting | Secret on the wire | Who can connect | Open port on the server |
| --- | --- | --- | --- | --- |
| Direct SOCKS | `SOCKS` | SOCKS password in clear text | Anyone who knows or sniffs the password | SOCKS port |
| SSH tunnel | `SSH_HOST` | Nothing (key authentication) | Holders of the SSH key | SSH port |
| Mutual TLS | `TLS_HOST` | Nothing (certificates) | Holders of a client certificate | TLS port |

Observation from the author's setup: ssh costs roughly 30 percent more CPU than direct SOCKS on a 2-core NAS; TLS was not measured yet.

## Live stats page

Open `http://<proxy-host>:3128/stats` (the page) or `/stats.json` (the same data as JSON). It shows:

- an overall verdict: source problem, client problem, buffer low or ok;
- per connection: speed from upstream and to Kodi, queue fill, seconds of buffered video, graphs of the last two minutes, and markers for upstream gaps;
- CPU and memory of the proxy process and of the host;
- recently closed connections (very short ones are marked, they are Kodi seek probes) and an event list (OPEN, CLOSE, GAP, EMPTY, REJECT, ERROR).

The thresholds behind the verdicts are listed in [docs/architecture.md](docs/architecture.md). Set `STATS=false` to turn the page off.

## Monitor

`monitor/` contains a stability monitor for the line itself: it pulls a constant-rate iperf3 stream (alternating UDP and TCP rounds) from an iperf3 server and pings a few targets in parallel, writing per-second logs. Use it to tell whether a stall comes from the line, the server or the host. See [monitor/README.md](monitor/README.md) and [docs/monitor-howto.md](docs/monitor-howto.md).

## Security notes

- Access is limited to the `ALLOW` list. Everything else is refused with 403 and logged as REJECT.
- This is not a general-purpose open proxy and must never be exposed to the internet. Do not forward its port on your router.
- Put SOCKS credentials in the env file (`.env`, mode 600) and never in command line flags, because flags are visible in the process list.
- Firewall your SOCKS server so that only your own public IP can reach it.
- Or do not expose the SOCKS server at all: bind it to `127.0.0.1` and use the [SSH tunnel](#ssh-tunnel-to-the-socks-server). Then only the SSH port is open, with key authentication and a pinned host key.
- Or use the [mutual-TLS tunnel](#mutual-tls-tunnel-stunnel): no password on the wire, and only holders of a client certificate can connect to the open TLS port.
- HTTPS is tunnelled with CONNECT and is never decrypted. The proxy only sees the target host name and the amount of data.
- `/stats` has no authentication. Anyone in the `ALLOW` networks can read it; it shows host names of the streams being played.
- Optionally restrict target ports with `PORTS=80,443`.

## Limitations

- HTTPS is tunnelled, never decrypted, so the proxy cannot split a stream into parallel range requests. Speeding up a single slow connection is only possible by changing its path (the SOCKS exit).
- Addons that fetch the video outside Kodi's proxy setting bypass the proxy (one such addon was seen). Check `/stats` to see whether the stream really passes through.
- The queue hides dropouts only up to its size. A line that is down for longer than the buffered video lasts still stalls the player.
- The queue lives in RAM first (8 MB head) and only the overflow goes to disk, so a player that keeps up never touches the disk. When a lot is buffered, the disk part is per connection and a slow disk can become the bottleneck.

## Development

The tests are plain Python scripts with no third-party dependencies. Each one prints `PASS` when it succeeds:

```bash
cd proxy
for t in test_*.py; do echo "== $t"; python3 "$t" || break; done
```

Shell scripts are checked with `bash -n script.sh`. GitHub Actions runs the same on pull requests (`.github/workflows/tests.yml`); pushes to `main` and tags build and publish the image (`.github/workflows/docker.yml`).

## Contributing and versioning

- Versions have the format `YYYYMMDD.X`: the date of the release and a counter for that day. The workflow computes the next one and creates the git tag.
- Commit messages follow [Conventional Commits](https://www.conventionalcommits.org/) (`feat:`, `fix:`, `docs:`, `chore:` ...).
- Every change goes into [CHANGELOG.md](CHANGELOG.md) under New, Changed, Fixed, Security or Breaking changes.
- Keep changes small, add or update a `test_*.py` for behaviour changes, and do not commit real host names, IPs or credentials.

## License

MIT, see [LICENSE](LICENSE). (c) 2026 Miroslav Dvorak.

## Support

If kodi-hilfer saves your evening, you can support the work:

<div align="center">

[!["Buy Me A Coffee"](https://www.buymeacoffee.com/assets/img/custom_images/orange_img.png)](https://www.buymeacoffee.com/mirecekd) [!["PayPal.me"](https://www.paypalobjects.com/en_US/i/btn/btn_donateCC_LG.gif)](https://www.paypal.com/donate/?business=LJ5ZF7Q9KMTRW&no_recurring=0&currency_code=USD)

</div>
