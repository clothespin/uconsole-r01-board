#!/usr/bin/env python3
"""Count NMEA sentences (and GSV in particular) on one serial port for N seconds.

    gnss-port-scan.py /dev/sim7600/nmea 60

Prints one line: sentences / GSV count / the first GSV seen.  Used to prove
whether a port is filtered or the receiver really is silent.
"""
import os
import select
import sys
import termios
import time
import tty


def main(dev, seconds):
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)

    start = time.time()
    buf = b""
    end = start + seconds
    sentences = 0
    gsv = []
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if not r:
            continue
        try:
            data = os.read(fd, 8192)
        except OSError:
            break
        buf += data
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
            if s.startswith("$"):
                sentences += 1
                if "GSV" in s:
                    gsv.append(f"+{time.time() - start:7.1f}s {s}")
    print(f"  sentences={sentences} gsv={len(gsv)}")
    for line in gsv[:20]:
        print(f"  {line[:110]}")
    if len(gsv) > 20:
        print(f"  ... {len(gsv) - 20} more")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1], int(sys.argv[2])))
