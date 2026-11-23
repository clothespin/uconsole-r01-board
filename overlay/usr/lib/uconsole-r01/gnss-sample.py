#!/usr/bin/env python3
"""Sample one NMEA port and summarise it.

    gnss-sample.py <tty> <seconds>

Prints sentence counts per type, satellites with a non-zero C/N0 (union over all
GSV sentences), the best C/N0, and the last GGA/GSA lines seen.  This is the
measurement that distinguishes "receiver hears nothing" (no GSV, or GSV with all
blank C/N0) from "receiver hears satellites but has no fix" (GSA mode 1).
"""
import os
import select
import sys
import termios
import time
import tty

port = sys.argv[1]
secs = float(sys.argv[2]) if len(sys.argv) > 2 else 30.0

fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)

counts = {}
sats = {}
last = {"GGA": "", "GSA": "", "GSV": "", "RMC": ""}
buf, end = b"", time.time() + secs
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.3)
    if r:
        try:
            buf += os.read(fd, 8192)
        except OSError:
            break
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
        if not s.startswith("$"):
            continue
        body = s[1:6]
        counts[body] = counts.get(body, 0) + 1
        if "GSV" in body:
            last["GSV"] = s
            parts = s.split("*")[0].split(",")
            for i in range(4, len(parts) - 3, 4):
                try:
                    cno = float(parts[i + 3])
                except (ValueError, IndexError):
                    continue
                if cno > 0:
                    sats[parts[i]] = max(sats.get(parts[i], 0.0), cno)
        elif body.endswith("GGA"):
            last["GGA"] = s
        elif body.endswith("GSA"):
            last["GSA"] = s
        elif body.endswith("RMC"):
            last["RMC"] = s
os.close(fd)

print(f"port={port} window={secs:.0f}s")
print("counts:", ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
print(f"sats_with_cno={len(sats)} best_cno={max(sats.values()) if sats else 0:.0f}")
if sats:
    print("cno:", ", ".join(f"{k}={v:.0f}" for k, v in sorted(sats.items(), key=lambda kv: -kv[1])))
for k, v in last.items():
    if v:
        print(f"last {k}: {v}")
