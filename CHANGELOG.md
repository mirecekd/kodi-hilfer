# Changelog

Versions use the format `YYYYMMDD.X` (date plus a counter for that day). Each version lists
changes under these categories: New, Changed, Fixed, Security, Breaking changes.

## 20261127.1 - initial release

### New

- HTTP and CONNECT proxy for Kodi, meant for a NAS or any always-on box on the LAN.
- Deep per-connection read-ahead queue on disk (default 1 GB) that hides short line dropouts from the player.
- Optional upstream through a SOCKS5 server (with user and password) in a cloud region.
- Read-ahead speed limit (`RATE_MBIT`).
- Lazy start: no read-ahead for short Kodi seek probes (`LAZY`, `LAZY_MB`, `LAZY_SEC`).
- Live page `/stats` and `/stats.json` with verdicts (source problem, client problem, buffer low, ok),
  per-connection graphs, CPU and memory of the proxy and the host, and an event list.
- One settings module: every setting can be given as environment variable or command line flag.
- Docker image for linux/amd64, linux/arm64 and linux/arm/v7, plus `docker-compose.yml`.
- `monitor/`: constant-rate iperf3 plus ping stability monitor for the satellite line.
- GitHub Actions: tests on pull requests, image build and push to ghcr.io on `main` and tags.

### Changed

- Nothing yet.

### Fixed

- Nothing yet.

### Security

- Clients are limited to an allow list of networks (`ALLOW`).
- Target ports can be restricted (`PORTS`).
- HTTPS is tunnelled with CONNECT and is never decrypted.

### Breaking changes

- None.
