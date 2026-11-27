# Line stability monitor

A constant-rate `iperf3` stream plus `ping`, logged once per second. It answers one question: when playback stalls, is it the line or the hosting service?

It is separate from the proxy and has no dependencies except `iperf3`, `ping`, `bash` and (for the report) `gawk`.

## Why this shape

- The client pulls the stream **in reverse mode** (`-R`): the server sends, like a video download.
- It runs at a **constant rate** close to your highest bitrate, for example 40 Mbit/s. A speed test shows peaks, a constant stream shows dropouts.
- UDP rounds show loss bursts per second. TCP rounds show what a player would really get.
- Satellite handovers (Starlink re-selects a satellite about every 15 seconds) appear as short loss bursts in a regular rhythm.

## Server

Any machine with a good path to you, for example a small cloud VM. Open the port **only to your own public IP**.

```
iperf3 -s -p 5201
```

Or as a service: copy `iperf3-server.service` to `/etc/systemd/system/` and run `systemctl enable --now iperf3-server`.

## Client

Run it on a wired device on the line you want to watch.

```
./monitor.sh -s SERVER_HOST -r 40
```

Options (flags win over environment variables):

| Flag | Env | Default | Meaning |
|---|---|---|---|
| `-s`, `--server` | `KH_SERVER` | none, required | iperf3 server |
| `-p`, `--port` | `KH_PORT` | 5201 | iperf3 port |
| `-r`, `--rate` | `KH_RATE` | 40 | stream rate in Mbit/s |
| `--udp-sec` | `KH_UDP_SEC` | 120 | length of a UDP round |
| `--tcp-sec` | `KH_TCP_SEC` | 600 | length of a TCP round |
| `--no-udp`, `--no-tcp` | | | skip a protocol |
| `--ping-targets` | `KH_PING_TARGETS` | `1.1.1.1,8.8.8.8` | comma separated ping targets |
| `-d`, `--logdir` | `KH_LOGDIR` | `./logs` | where logs are written |
| `--reverse`, `--no-reverse` | | reverse | direction of the stream |

Rounds alternate UDP and TCP and run until you stop it with Ctrl-C. Child processes are stopped on exit.

To run it permanently, copy the scripts to `/opt/kodi-hilfer/monitor/`, copy `monitor.env.example` to `/etc/kodi-hilfer/monitor.env`, set `KH_SERVER`, and install `kodi-hilfer-monitor.service`.

## Report

```
./report.sh -r 40
```

It prints three parts:

1. Seconds below `rate * 0.9` for UDP and TCP (`--low-ratio` changes the factor).
2. UDP seconds with more than 1 percent loss.
3. Gaps (missing ping replies) and replies slower than 150 ms, per target.

Needs `gawk`; `mawk` is not enough.

Format of the output (made-up numbers, for illustration only):

```
== tcp: seconds total / below 36.00 Mbit/s ==
  1290 s, 149 low (11.55%)
== UDP seconds with loss > 1% ==
  2026-01-01 20:00:12  loss 25%
== ping-1.1.1.1.log: lost seqs / RTT > 150 ms ==
  2400 replies, 4 gaps, 1 slow
```

Compare the times of low seconds with the time a stall happened. If the line is clean at that moment, look at the hosting service, the player or the home network instead.

## Troubleshooting

- `the server is busy running a test`: iperf3 handles one test at a time. Another client is connected, or an earlier run was killed.
- `Connection refused`: server not running or a firewall closes the port.
- `report.sh: gawk is required`: `apt install gawk`.
- Test the tool itself: `./test_monitor.sh` starts a local server and checks that logs and report work, and that no processes are left behind.
