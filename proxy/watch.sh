#!/bin/bash
# proxy/watch.sh
# Live view of the open proxy connections. Usage: watch.sh [url]
# The url is http://HOST:PORT/stats.json of the proxy, from the argument or the env KODI_PROXY_URL.
# One line per open connection, redrawn in place every second. Stop with Ctrl-C.
# Columns: id, client, target, up = from upstream, down = to the player (Mbit/s), queue = prefetched MB, state.
url="${1:-$KODI_PROXY_URL}"
if [ -z "$url" ]; then
  echo "usage: $0 http://HOST:PORT/stats.json   (or set KODI_PROXY_URL)" >&2
  exit 1
fi
trap 'printf "\n"; exit 0' INT TERM
while true; do
  out=$(curl -fsS --max-time 3 "$url" 2>&1 | python3 -c '
import json, sys
raw = sys.stdin.read()
try:
    d = json.loads(raw)
except ValueError:
    print("no data: " + raw.strip()[:70])
    raise SystemExit
rows = ["#%-4d %-15s %-28.28s up %6.1f  down %6.1f  queue %5.0f MB  %s" % (
    c["id"], c["client"], c["host"], c["up_mbit"], c["down_mbit"], c["queue_mb"], c["state"])
    for c in d["conns"]]
print("\n".join(rows) if rows else "no open connections")
')
  printf '\033[H\033[J%s\n' "$out"
  sleep 1
done
