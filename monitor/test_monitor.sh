#!/usr/bin/env bash
# monitor/test_monitor.sh
# Smoke test: local iperf3 server on a free port, ~8 s of monitor.sh, then report.sh.
HERE=$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)

if ! command -v iperf3 >/dev/null; then
  echo "SKIP: iperf3 is not installed"
  exit 0
fi

TMP=$(mktemp -d)
SERVER_PID=""
MONITOR_PID=""
cleanup() {
  [ -n "$MONITOR_PID" ] && kill "$MONITOR_PID" 2>/dev/null
  [ -n "$SERVER_PID" ] && kill "$SERVER_PID" 2>/dev/null
  wait 2>/dev/null
  rm -rf "$TMP"
}
trap cleanup EXIT
fail() { echo "FAIL: $1"; exit 1; }

# Pick a random free port and start the server on it (retry if the port was taken meanwhile).
for _ in 1 2 3 4 5; do
  PORT=$((20000 + RANDOM % 20000))
  iperf3 -s -B 127.0.0.1 -p "$PORT" >"$TMP/server.log" 2>&1 &
  SERVER_PID=$!
  sleep 1
  kill -0 "$SERVER_PID" 2>/dev/null && break
  SERVER_PID=""
done
[ -n "$SERVER_PID" ] || fail "could not start a local iperf3 server"

LOGS="$TMP/logs"
"$HERE/monitor.sh" -s 127.0.0.1 -p "$PORT" -r 5 --udp-sec 4 --tcp-sec 4 \
  --ping-targets 127.0.0.1 -d "$LOGS" >"$TMP/monitor.out" 2>&1 &
MONITOR_PID=$!
sleep 8
kill -TERM "$MONITOR_PID" 2>/dev/null
wait "$MONITOR_PID" 2>/dev/null
MONITOR_PID=""

for MODE in udp tcp; do
  LINES=$(grep -c 'Mbits/sec' "$LOGS/iperf-$MODE.log" 2>/dev/null)
  [ "${LINES:-0}" -gt 0 ] || fail "no per-second lines in iperf-$MODE.log"
  echo "ok: iperf-$MODE.log has $LINES rate lines"
done
grep -q 'time=' "$LOGS/ping-127.0.0.1.log" || fail "no replies in ping-127.0.0.1.log"
echo "ok: ping-127.0.0.1.log has replies"

if command -v gawk >/dev/null; then
  "$HERE/report.sh" -r 5 -d "$LOGS" >"$TMP/report.out" 2>&1 || fail "report.sh failed"
  grep -q '^== udp' "$TMP/report.out" && grep -q '^== tcp' "$TMP/report.out" || fail "report.sh printed no udp/tcp section"
  echo "ok: report.sh output:"
  sed 's/^/    /' "$TMP/report.out"
else
  echo "note: gawk missing, report.sh not tested"
fi

# No leftover processes. Patterns are anchored at the start so this script's own shell is not matched.
sleep 1
if pgrep -f "^[^ ]*iperf3 -c 127.0.0.1 -p $PORT" >/dev/null; then fail "iperf3 client still running"; fi
if pgrep -f "^[^ ]*ping -D -i 1 127.0.0.1" >/dev/null; then fail "ping still running"; fi
kill "$SERVER_PID" 2>/dev/null; wait "$SERVER_PID" 2>/dev/null; SERVER_PID=""
if pgrep -f "^[^ ]*iperf3 -s -B 127.0.0.1 -p $PORT" >/dev/null; then fail "iperf3 server still running"; fi
echo "ok: no leftover processes"
echo "PASS"
