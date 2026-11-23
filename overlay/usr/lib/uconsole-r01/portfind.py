#!/usr/bin/env python3
"""Find the modem tty that carries NMEA (or AT) *right now*.

    portfind.py --nmea     -> /dev/ttyUSB3
    portfind.py --at       -> /dev/ttyUSB3

Interface numbers are not stable: AT+CFUN=1,1 and any power event re-enumerate
the SIM7600 and the same function can come back as a different ttyUSB.  udev
symlinks therefore go stale, so consumers resolve the port at use time instead of
trusting /dev/ttyUSB-nmea.  The answer is cached in /run/uconsole-4g/port-<kind>
for 30 s to keep the probing cheap.
"""
import os
import select
import sys
import termios
import time
import tty

CANDIDATES = [f"/dev/ttyUSB{n}" for n in range(8)]
CACHE = "/run/uconsole-4g"
TTL = 30.0


def cached(kind):
    path = os.path.join(CACHE, f"port-{kind}")
    try:
        dev, when = open(path).read().split()
    except (OSError, ValueError):
        return None
    if time.time() - float(when) > TTL or not os.path.exists(dev):
        return None
    return dev


def remember(kind, dev):
    os.makedirs(CACHE, exist_ok=True)
    with open(os.path.join(CACHE, f"port-{kind}"), "w") as fh:
        fh.write(f"{dev} {time.time():.0f}\n")


def probe(dev, want_at, secs=2.0):
    """Return a score: 1 for AT (OK seen), or the NMEA sentence count for --nmea.

    Counting matters: every SIM7600 serial port emits a trickle of empty GGA/RMC
    sentences, so 'any $G line' selects the wrong port.  Sentence count alone is
    not enough either: on 2026-11-21 four ports were streaming NMEA (the module
    mirrors it), and the busiest one carried zero GSV while another carried the
    satellite list.  So GSV count is the primary key and sentence count only the
    tie-break.
    """
    try:
        fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return False
    try:
        tty.setraw(fd)
        a = termios.tcgetattr(fd)
        a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
        a[4] = a[5] = termios.B115200
        termios.tcsetattr(fd, termios.TCSANOW, a)
    except OSError:
        os.close(fd)
        return False
    if want_at:
        try:
            os.write(fd, b"AT\r")
        except OSError:
            os.close(fd)
            return False
    buf, end = b"", time.time() + secs
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.15)
        if r:
            try:
                buf += os.read(fd, 8192)
            except OSError:
                break
    try:
        os.close(fd)
    except OSError:
        pass
    text = buf.decode("ascii", "replace").replace("\x00", "")
    if want_at:
        return 1 if "OK" in text.split() else 0
    lines = [l for l in text.splitlines() if l.startswith("$G")]
    gsv = sum(1 for l in lines if "GSV" in l)
    return (gsv, len(lines))


def find_at():
    """The port that answers AT, so NMEA readers can leave it alone.

    Interface 02 answers AT *and* carries the fastest NMEA mirror.  Reading it as
    NMEA steals every AT reply, which shows up as "no reply" from at.sh and as an
    empty +CGPS? in the GPS scripts.
    """
    for dev in CANDIDATES:
        if os.path.exists(dev) and probe(dev, True):
            return dev
    return None


def main():
    kind = "at" if "--at" in sys.argv else "nmea"
    hit = cached(kind)
    if hit:
        print(hit)
        return 0
    at_port = None if kind == "at" else (cached("at") or find_at())
    best = None
    best_score = 0 if kind == "at" else (0, 0)
    for dev in CANDIDATES:
        if not os.path.exists(dev) or dev == at_port:
            continue
        score = probe(dev, kind == "at")
        if score > best_score:
            best, best_score = dev, score
        if kind == "at" and score:
            break
    if kind == "nmea" and best_score[1] < 5 and at_port:
        # Nothing else is streaming: fall back to the AT port's mirror.
        score = probe(at_port, False)
        if score[1] >= 5:
            best, best_score = at_port, score
    floor_ok = best_score >= 1 if kind == "at" else best_score[1] >= 5
    if best and floor_ok:
        remember(kind, best)
        print(best)
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
