#!/usr/bin/env bash
# monitor/report.sh
# Summarise the logs written by monitor.sh: seconds below a fraction of the target rate,
# UDP seconds with loss > 1%, gaps and slow replies in the ping logs.

usage() {
  cat <<USAGE
Usage: report.sh [options]

Options (environment variable in brackets; flags win over the environment):
  -r, --rate MBIT      target rate used by monitor.sh (KH_RATE, default 40)
      --low-ratio R    a second is "low" below RATE*R (default 0.9)
  -d, --logdir DIR     directory with the monitor.sh logs (KH_LOGDIR, default ./logs)
  -h, --help           show this help

Needs gawk (the match() function with an array argument is a gawk extension).
USAGE
}

die_usage() {
  echo "report.sh: $1" >&2
  usage >&2
  exit 2
}

RATE=${KH_RATE:-40}
LOW_RATIO=0.9
LOGDIR=${KH_LOGDIR:-./logs}

while [ $# -gt 0 ]; do
  case $1 in
    -r|--rate|--low-ratio|-d|--logdir)
      [ $# -ge 2 ] || die_usage "option $1 needs a value"
      case $1 in
        -r|--rate) RATE=$2 ;;
        --low-ratio) LOW_RATIO=$2 ;;
        -d|--logdir) LOGDIR=$2 ;;
      esac
      shift 2 ;;
    -h|--help) usage; exit 0 ;;
    *) die_usage "unknown argument: $1" ;;
  esac
done

case $RATE in ''|*[!0-9.]*) die_usage "rate must be a number in Mbit/s: '$RATE'" ;; esac
case $LOW_RATIO in ''|*[!0-9.]*) die_usage "low ratio must be a number such as 0.9: '$LOW_RATIO'" ;; esac

if ! command -v gawk >/dev/null; then
  echo "report.sh: gawk is required (only mawk or another awk was found)." >&2
  echo "Install it, for example: sudo apt install gawk" >&2
  exit 1
fi
[ -d "$LOGDIR" ] || { echo "report.sh: log directory not found: $LOGDIR" >&2; exit 1; }

LOW=$(gawk -v r="$RATE" -v q="$LOW_RATIO" 'BEGIN {printf "%.2f", r*q}')

for MODE in udp tcp; do
  F="$LOGDIR/iperf-$MODE.log"; [ -f "$F" ] || continue
  echo "== $MODE: seconds total / below ${LOW} Mbit/s =="
  gawk -v low="$LOW" '$0 ~ /Mbits\/sec/ && $0 !~ /sender|receiver/ {
    for (i=1;i<=NF;i++) if ($i=="Mbits/sec") r=$(i-1)
    n++; if (r+0<low+0) {b++; print "  LOW  " $1" "$2"  " r " Mbit/s  | " $0 > "/dev/stderr"}
  } END {printf "  %d s, %d low (%.2f%%)\n", n, b, (n?100*b/n:0)}' "$F" 2>&1 | tail -40
done

echo "== UDP seconds with loss > 1% =="
if [ -f "$LOGDIR/iperf-udp.log" ]; then
  gawk '/Mbits\/sec/ && /\(/ {match($0,/\(([0-9.e+-]+)%\)/,m); if (m[1]+0>1) print "  " $1" "$2"  loss "m[1]"%"}' \
    "$LOGDIR/iperf-udp.log" | tail -20
fi

for P in "$LOGDIR"/ping-*.log; do
  [ -f "$P" ] || continue
  echo "== $(basename "$P"): lost seqs / RTT > 150 ms =="
  gawk '/time=/ {match($0,/icmp_seq=([0-9]+)/,s); match($0,/time=([0-9.]+)/,t);
         if (last && s[1]>last+1) {gaps++; print "  GAP  seq " last "->" s[1]}
         if (t[1]>150) {slow++}; last=s[1]; n++}
       END {printf "  %d replies, %d gaps, %d slow\n", n, gaps, slow}' "$P" | tail -15
done
