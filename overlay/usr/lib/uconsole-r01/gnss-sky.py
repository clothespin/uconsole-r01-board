#!/usr/bin/env python3
"""Record GNSS for a sky test: raw NMEA to a file, a 10 s summary line to a log.

    systemd-run --unit=gnss-sky --collect /usr/bin/python3 \
        /usr/lib/uconsole-r01/gnss-sky.py 900

Everything is timestamped both with the host clock and with the GPS UTC time in
the sentences, so the track can be reconciled with the operator's own notes.
"""
import os
import select
import subprocess
import sys
import termios
import time
import tty

def _resolve(kind: str, fallback: str) -> str:
    """Ask portfind for the tty carrying <kind> right now; symlinks go stale."""
    try:
        out = subprocess.check_output(
            ["/usr/bin/python3", "/usr/lib/uconsole-r01/portfind.py", f"--{kind}"],
            text=True, stderr=subprocess.DEVNULL).strip()
    except (OSError, subprocess.CalledProcessError):
        return fallback
    return out or fallback



NMEA = "/dev/ttyUSB-nmea"   # replaced at runtime by _resolve("nmea", ...)
RAW = "/var/log/gnss-sky.nmea"
LOG = "/var/log/gnss-sky.log"
SUMMARY_EVERY = 10.0


def open_nmea():
    fd = os.open(_resolve("nmea", NMEA), os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def dm_to_deg(v, hemi):
    if not v:
        return None
    try:
        raw = float(v)
    except ValueError:
        return None
    deg = int(raw // 100)
    minutes = raw - deg * 100
    out = deg + minutes / 60
    if hemi in ("S", "W"):
        out = -out
    return out


class State:
    def __init__(self):
        self.sats = {}          # constellation+prn -> last CNo
        self.fix = ""
        self.sats_used = ""
        self.hdop = ""
        self.lat = self.lon = self.alt = None
        self.speed = self.course = None
        self.utc = ""
        self.sentences = 0
        self.first_fix = None

    def feed(self, s):
        self.sentences += 1
        t = s[:6]
        if s.endswith(tuple("0123456789ABCDEFabcdef")) and "*" in s:
            s = s.split("*")[0]
        p = s.split(",")
        if "GSV" in t:
            const = t[1:3]
            # $GxGSV,total,seq,sv_in_view,{prn,elev,azim,cno}*
            for i in range(4, len(p) - 3, 4):
                prn, cno = p[i], p[i + 3]
                if cno.isdigit():
                    self.sats[f"{const}{prn}"] = int(cno)
        elif t.endswith("GGA"):
            if len(p) > 9:
                self.utc = p[1]
                self.fix = p[6]
                self.sats_used = p[7]
                self.lat = dm_to_deg(p[2], p[3])
                self.lon = dm_to_deg(p[4], p[5])
                self.alt = p[9]
                if self.fix in ("1", "2") and self.first_fix is None:
                    self.first_fix = time.time()
        elif t.endswith("RMC"):
            if len(p) > 8:
                self.utc = p[1]
                try:
                    self.speed = float(p[7]) * 1.852
                except ValueError:
                    self.speed = None
                try:
                    self.course = float(p[8])
                except ValueError:
                    self.course = None
        elif t.endswith("GSA"):
            for f in p[1:]:
                pass
            if len(p) > 16:
                self.hdop = p[16]

    def summary(self, t0):
        best = max(self.sats.values()) if self.sats else 0
        strong = sorted((c for c in self.sats.values() if c >= 20), reverse=True)
        return (f"{time.strftime('%H:%M:%S')} t+{int(time.time() - t0):4d}s "
                f"fix={self.fix or '-'} used={self.sats_used or '-':>2} "
                f"view={len(self.sats):2d} best={best:2.0f} hdop={self.hdop or '-':>4} "
                f"sat={self.lat if self.lat is not None else float('nan'):.6f},"
                f"{self.lon if self.lon is not None else float('nan'):.6f} "
                f"alt={self.alt or '-':>7} kmh={0 if self.speed is None else self.speed:4.0f} "
                f"strong={len(strong)}")


def main():
    seconds = float(sys.argv[1]) if len(sys.argv) > 1 else 900
    fd = open_nmea()
    st = State()
    t0 = time.time()
    nxt = t0
    raw = open(RAW, "a", buffering=1)
    log = open(LOG, "a", buffering=1)
    log.write(f"[{time.strftime('%H:%M:%S')}] start {seconds:.0f}s\n")
    buf = b""
    end = t0 + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if r:
            try:
                chunk = os.read(fd, 8192)
            except OSError:
                break
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
                if s.startswith("$"):
                    raw.write(f"{time.time():.3f} {s}\n")
                    st.feed(s)
        if time.time() >= nxt:
            log.write(st.summary(t0) + "\n")
            nxt += SUMMARY_EVERY
    log.write(f"[{time.strftime('%H:%M:%S')}] stop sentences={st.sentences}\n")


if __name__ == "__main__":
    main()
