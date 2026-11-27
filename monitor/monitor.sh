#!/usr/bin/env bash
# monitor/monitor.sh
# Line stability monitor (runs on the client at home). Pulls a constant-rate iperf3
# stream from a server and pings in parallel. Alternates UDP and TCP rounds;
# per-second lines go to the log directory. Summarise them with report.sh.

usage() {
  cat <<USAGE
Usage: monitor.sh -s SERVER [options]

Options (environment variable in brackets; flags win over the environment):
  -s, --server HOST        iperf3 server to pull from (KH_SERVER), required
  -p, --port N             iperf3 server port (KH_PORT, default 5201)
  -r, --rate MBIT          constant stream rate in Mbit/s (KH_RATE, default 40)
      --udp-sec N          length of one UDP round in seconds (KH_UDP_SEC, default 120)
      --tcp-sec N          length of one TCP round in seconds (KH_TCP_SEC, default 600)
      --no-udp             skip the UDP rounds
      --no-tcp             skip the TCP rounds
      --ping-targets LIST  comma separated hosts to ping (KH_PING_TARGETS, default 1.1.1.1,8.8.8.8)
  -d, --logdir DIR         where logs are written (KH_LOGDIR, default ./logs)
      --reverse            server sends to this client, like a video download (default)
      --no-reverse         client sends to the server
  -h, --help               show this help
USAGE
}

die_usage() {
  echo "monitor.sh: $1" >&2
  usage >&2
  exit 2
}

SERVER=${KH_SERVER:-}
PORT=${KH_PORT:-5201}
RATE=${KH_RATE:-40}
UDP_SEC=${KH_UDP_SEC:-120}
TCP_SEC=${KH_TCP_SEC:-600}
PING_TARGETS=${KH_PING_TARGETS:-1.1.1.1,8.8.8.8}
LOGDIR=${KH_LOGDIR:-./logs}
RUN_UDP=1
RUN_TCP=1
REVERSE=1

while [ $# -gt 0 ]; do
  case $1 in
    -s|--server|-p|--port|-r|--rate|--udp-sec|--tcp-sec|--ping-targets|-d|--logdir)
      [ $# -ge 2 ] || die_usage "option $1 needs a value"
      case $1 in
        -s|--server) SERVER=$2 ;;
        -p|--port) PORT=$2 ;;
        -r|--rate) RATE=$2 ;;
        --udp-sec) UDP_SEC=$2 ;;
        --tcp-sec) TCP_SEC=$2 ;;
        --ping-targets) PING_TARGETS=$2 ;;
        -d|--logdir) LOGDIR=$2 ;;
      esac
      shift 2 ;;
    --no-udp) RUN_UDP=0; shift ;;
    --no-tcp) RUN_TCP=0; shift ;;
    --reverse) REVERSE=1; shift ;;
    --no-reverse) REVERSE=0; shift ;;
    -h|--help) usage; exit 0 ;;
    *) die_usage "unknown argument: $1" ;;
  esac
done

[ -n "$SERVER" ] || die_usage "no server given (-s HOST or KH_SERVER)"
for NUM in "$PORT" "$UDP_SEC" "$TCP_SEC"; do
  case $NUM in ''|*[!0-9]*|0) die_usage "not a positive integer: '$NUM'" ;; esac
done
case $RATE in ''|*[!0-9.]*) die_usage "rate must be a number in Mbit/s: '$RATE'" ;; esac
[ "$RUN_UDP" = 1 ] || [ "$RUN_TCP" = 1 ] || die_usage "--no-udp and --no-tcp together leave nothing to run"
command -v iperf3 >/dev/null || { echo "monitor.sh: iperf3 not found in PATH" >&2; exit 1; }
command -v ping >/dev/null || { echo "monitor.sh: ping not found in PATH" >&2; exit 1; }

mkdir -p "$LOGDIR" || exit 1

# Every background process is tracked here and stopped on exit (never pkill -f).
CHILD_PIDS=()
cleanup() {
  trap '' INT TERM
  local pid
  for pid in "${CHILD_PIDS[@]}"; do kill "$pid" 2>/dev/null; done
  wait 2>/dev/null
}
trap 'cleanup; exit 130' INT
trap 'cleanup; exit 143' TERM
trap cleanup EXIT

# Run a command in the background, remember its PID, wait for it (interruptible by the traps).
run_tracked() {
  "$@" &
  CHILD_PIDS+=("$!")
  wait "$!"
  local rc=$?
  local keep=() pid
  for pid in "${CHILD_PIDS[@]}"; do [ "$pid" = "$!" ] || keep+=("$pid"); done
  CHILD_PIDS=("${keep[@]}")
  return "$rc"
}

# Continuous latency: 1 packet/s to every target.
IFS=',' read -r -a TARGETS <<<"$PING_TARGETS"
for TARGET in "${TARGETS[@]}"; do
  [ -n "$TARGET" ] || continue
  ping -D -i 1 "$TARGET" >>"$LOGDIR/ping-$TARGET.log" 2>&1 &
  CHILD_PIDS+=("$!")
done

MODES=()
[ "$RUN_UDP" = 1 ] && MODES+=(udp)
[ "$RUN_TCP" = 1 ] && MODES+=(tcp)

while true; do
  for MODE in "${MODES[@]}"; do
    # UDP rounds are short: a long UDP run can go silent after a few minutes; TCP is what a player uses.
    OPTS=()
    SECONDS_LEFT=$TCP_SEC
    if [ "$MODE" = udp ]; then OPTS+=(-u); SECONDS_LEFT=$UDP_SEC; fi
    # -R: server sends (like a download). --timestamps: wall-clock time on every line.
    [ "$REVERSE" = 1 ] && OPTS+=(-R)
    run_tracked iperf3 -c "$SERVER" -p "$PORT" "${OPTS[@]}" -b "${RATE}M" -t "$SECONDS_LEFT" -i 1 \
      --connect-timeout 5000 --forceflush --timestamps='%F %T ' \
      >>"$LOGDIR/iperf-$MODE.log" 2>&1 || run_tracked sleep 30
    run_tracked sleep 2
  done
done
