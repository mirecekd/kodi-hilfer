# Changelog

Versions are `YYYYMMDD.X` (build day and the counter of that day).

## [Unreleased]

### New

- Each connection card on the stats page shows `http` or `https` and, when known, the played file name (`scheme` and `name` in `/stats.json`). The name is visible only for plain http, or carried over from an http redirect to an https connection to the same CDN domain; other query parameters such as tokens are never kept. `proxy/test_names.py` covers it.

## [20261228.2] - 2026-12-28

### Changed

- The stats page says "proxy host" instead of "NAS" for the CPU and memory of the machine the proxy runs on (graph legend and tiles, English and Czech).

## [20261228.1] - 2026-12-28

### Changed

- A connection over `MAX_CONN` now waits up to 10 s for a free slot instead of being closed at once, so a burst of add-on searches no longer fails.
- Error lines and `ERROR` events name the target (`host:port`).

## [20261129.1] - 2026-11-29

### New

- `DIRECT_HOSTS`: host names (`api.example.com`, `*.example.com`, `.example.com`) that connect straight from the proxy machine instead of through `SOCKS`, `SSH_HOST` or `TLS_HOST`. For a service that refuses the address of the cloud server (HTTP 429 from a datacentre range) while its download hosts stay in the tunnel. The stats page marks these connections with `[direct]`. `proxy/test_route.py` covers the matching (look-alike hosts do not match) and an end to end run.
- GitHub Releases: every push to `main` that passes the tests gets the next free version as a git tag and a GitHub Release with generated notes (`Release` workflow, `scripts/release.py`). The image is pushed to `ghcr.io/mirecekd/kodi-hilfer` as `<version>` and `latest` for linux/amd64 and linux/arm64.
- The running version is reported as the key `version` in `/stats.json` and in the footer of the stats page (image build arg `KODI_HILFER_VERSION`, fallback `proxy/version.py`).
- `scripts/privacy_scan.py` with a pre-commit hook (`scripts/install-hooks.sh`) and a `privacy` job in CI that refuse private files, company words and key-like strings.

### Changed

- README restyled in the Copper layout (banner, badges, emoji sections, mermaid architecture diagram, support buttons); the tunnel sections are shorter where they repeated each other.
- The old `docker.yml` workflow is replaced by `release.yml`; `tests.yml` can be called by it.

## [20261128.2] - 2026-11-28

### Changed

- Release pipeline test builds (tags `20261128.1` and `20261128.2`).

## [20261127.5] - 2026-11-27

### Changed

- Read-ahead is now limited by what the client really takes: `AHEAD_SEC` (default 120) seconds of the client's average rate over the last 15 s, but at least `AHEAD_MIN_MB` (default 16). Before, a connection that Kodi opened and never read could pull the whole `BUF_MB` from the hosting service (seen in practice: two connections of one film read 1243 MB and 1253 MB while the player took 45 MB). In a reproduction on a Raspberry Pi 5 the same case now stays at about 210 MB and 24 MB, and a steady 40 Mbit/s reader still builds a buffer of more than two minutes.
- `AHEAD_SEC=0` restores the old unlimited behaviour.

### New

- `proxy/test_ahead.py` covers the limit with a unit test and end to end runs (idle, stopped and steady readers) and fails when the limit is removed.

## [20261127.4] - 2026-11-27

### Changed

- The per-connection queue keeps the first 8 MB in RAM and writes to disk only the overflow, so a player that keeps up never touches the disk.
- Chunk size raised from 64 kB to 256 kB. On the author's 2-core NAS the proxy process dropped from about 52 percent to about 17 percent of one core at roughly 100 Mbit/s (measured with a benchmark in `tools/bench_relay.py`); the profile showed that thread hops and asyncio callbacks per chunk dominated, not the disk.
- The stats page shows durations as days, hours and minutes instead of raw seconds.

### Fixed

- A waiting reader is now woken when data lands in the RAM head (without this the proxy could stall).

### New

- `tools/bench_relay.py`: a reproducible CPU benchmark of the data path (fast and slow client).
- `proxy/test_diskq.py`: content, order and wake-up tests for the queue.

## [20261127.3] - 2026-11-27

### New

- Optional mutual-TLS tunnel to the SOCKS server (`TLS_HOST`, `TLS_CERT`, `TLS_KEY`, `TLS_CA`, `TLS_SOCKS`). The proxy supervises a system `stunnel` client and restarts it with a back-off. No SOCKS password crosses the wire and only holders of a client certificate can connect. The Docker image now contains `stunnel`.
- `tools/make-tls-certs.sh` creates a private CA, a server certificate and a client certificate with `openssl`.
- `TLS_HOST` cannot be combined with `SOCKS` or `SSH_HOST`.
- The tunnel status on the stats page shows the kind of the tunnel (`ssh` or `tls`).

## [20261127.2] - 2026-11-27

### New

- Optional SSH tunnel to the SOCKS server (`SSH_HOST`, `SSH_PORT`, `SSH_USER`, `SSH_KEY`,
  `SSH_KNOWN_HOSTS`, `SSH_SOCKS`, `SSH_KEEPALIVE`). The proxy supervises a system `ssh` client
  and restarts it with a back-off, so the SOCKS server can listen on `127.0.0.1` only and only
  the SSH port is open. The Docker image now contains `openssh-client`.
- Host key checking is mandatory (a known_hosts file is required), there is no trust on first use.
- `SSH_HOST` cannot be combined with `SOCKS`.

## [20261127.1] - 2026-11-27

### New

- HTTP and CONNECT proxy for Kodi, meant for a NAS or any always-on box on the LAN.
- Deep per-connection read-ahead queue on disk (default 1 GB) that hides short line dropouts from the player.
- Optional upstream through a SOCKS5 server (with user and password) in a cloud region.
- Read-ahead speed limit (`RATE_MBIT`).
- Lazy start: no read-ahead for short Kodi seek probes (`LAZY`, `LAZY_MB`, `LAZY_SEC`).
- Live page `/stats` and `/stats.json` with verdicts (source problem, client problem, buffer low, ok),
  per-connection graphs, CPU and memory of the proxy and the host, and an event list.
- One settings module: every setting can be given as environment variable or command line flag.
- Docker image for linux/amd64 and linux/arm64, plus `docker-compose.yml`.
- `monitor/`: constant-rate iperf3 plus ping stability monitor for the satellite line.
- GitHub Actions: tests on pull requests, image build and push to ghcr.io on `main` and tags.

### Security

- Clients are limited to an allow list of networks (`ALLOW`).
- Target ports can be restricted (`PORTS`).
- HTTPS is tunnelled with CONNECT and is never decrypted.
