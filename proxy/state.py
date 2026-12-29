# proxy/state.py
"""Shared live state. relay.py writes it, stats.py only reads it.

Connection record (dict), kept in `conns` while open and copied to `closed` afterwards:
  id        int       sequence number, same as the #N in the log
  client    str       client IP
  host      str       target host name
  port      int
  scheme    str       "http" or "https" (CONNECT to another port than 80)
  name      str       played file name when known, else "" (see names.py)
  t0, t1    float     epoch seconds, t1 is None while open
  up        int       bytes read from upstream so far
  down      int       bytes delivered to the client so far
  queue     int       bytes now waiting in the disk queue
  cap       int       queue capacity in bytes
  empty     int       number of BUFFER EMPTY events
  gaps      int       number of UPSTREAM GAP events (upstream silent > 1 s)
  max_gap   float     longest upstream gap in seconds
  lazy      bool      True until read-ahead was unlocked (client took LAZY_MB)
  samples   deque     one tuple per second: (epoch, up_mbit, down_mbit, queue_mb), maxlen 900
"""
import time
from collections import deque

STARTED = time.time()
tunnel = None   # tunnel.Tunnel when the SSH tunnel is configured, set by relay.py
conns = {}
closed = deque(maxlen=200)
events = deque(maxlen=300)   # dicts: {"t": epoch, "id": int, "kind": GAP|EMPTY|ERROR|OPEN|CLOSE, "text": str}


def event(cid, kind, text=""):
    events.append({"t": time.time(), "id": cid, "kind": kind, "text": text})


def open_conn(cid, client, host, port, cap):
    c = {"id": cid, "client": client, "host": host, "port": port, "t0": time.time(), "t1": None,
         "up": 0, "down": 0, "queue": 0, "cap": cap, "empty": 0, "gaps": 0, "max_gap": 0.0,
         "lazy": True, "samples": deque(maxlen=900)}
    conns[cid] = c
    event(cid, "OPEN", f"{client} > {host}:{port}")
    return c


def close_conn(cid):
    c = conns.pop(cid, None)
    if c:
        c["t1"] = time.time()
        closed.append(c)
        event(cid, "CLOSE", f"up {c['up'] >> 20} MB, down {c['down'] >> 20} MB")
