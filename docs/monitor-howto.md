# Monitor how-to

The `monitor/` directory holds a constant-rate iperf3 plus ping stability monitor for the line. It is separate from the proxy and is useful to find out whether stalls come from the line or from the hosting service.

The full instructions (server setup, flags, environment variables, reading the report) are in [monitor/README.md](../monitor/README.md).

In short:

1. Run `iperf3 -s` on a server in the cloud (a systemd unit is provided in `monitor/`).
2. Run `monitor/monitor.sh` on a device on the line you want to watch. It pulls a constant-rate stream (alternating UDP and TCP rounds) and pings a few targets, writing one log line per second.
3. Run `monitor/report.sh` to summarise loss bursts and latency spikes.

If the monitor shows loss bursts at regular intervals (for Starlink, satellite handovers about every 15 seconds), a deeper proxy queue (`BUF_MB`) is the right answer. See [tuning.md](tuning.md).
