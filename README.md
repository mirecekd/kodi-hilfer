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

Prebuilt images for linux/amd64, linux/arm64 and linux/arm/v7 are published to the GitHub container registry. Replace `OWNER` with the owner of this repository, or build the image yourself with `docker build -t kodi-hilfer ./proxy`.

```bash
cp .env.example .env
chmod 600 .env
mkdir -p queue && chown 65534 queue

docker run -d --name kodi-hilfer --restart unless-stopped \
  --env-file .env -e QDIR=/q \
  -v "$PWD/queue:/q" \
  -p 3128:3128 \
  ghcr.io/OWNER/kodi-hilfer:latest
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
| `--buf-mb` | `BUF_MB` | `1024` | Queue size per connection in MB, stored on disk. |
| `--qdir` | `QDIR` | empty (system temp dir) | Directory for the queue files. |
| `--rate-mbit` | `RATE_MBIT` | `150.0` | Read-ahead speed limit from upstream in Mbit/s, 0 = unlimited. |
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
- HTTPS is tunnelled with CONNECT and is never decrypted. The proxy only sees the target host name and the amount of data.
- `/stats` has no authentication. Anyone in the `ALLOW` networks can read it; it shows host names of the streams being played.
- Optionally restrict target ports with `PORTS=80,443`.

## Limitations

- HTTPS is tunnelled, never decrypted, so the proxy cannot split a stream into parallel range requests. Speeding up a single slow connection is only possible by changing its path (the SOCKS exit).
- Addons that fetch the video outside Kodi's proxy setting bypass the proxy (one such addon was seen). Check `/stats` to see whether the stream really passes through.
- The queue hides dropouts only up to its size. A line that is down for longer than the buffered video lasts still stalls the player.
- The queue is on disk and per connection; a slow disk can become the bottleneck.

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
