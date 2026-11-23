#!/usr/bin/env python3
"""Keep a rolling NMEA log on disk so GNSS is recorded even with no network.

The uConsole is battery-powered and usually offline (no Wi-Fi) exactly when it
has sky, so anything that only exists in gpsd's memory or in a live SSH session
is lost. This daemon appends every sentence from the modem's NMEA port to
/var/log/gnss.log, rotating at 8 MiB and keeping one previous file.

    systemctl status gnss-log        # unit: gnss-log.service
    tail -2 /var/log/gnss.log        # latest sentences
"""
import os
import pathlib
import select
import sys
import termios
import time
import tty

LOG = pathlib.Path("/var/log/gnss.log")
STATE = pathlib.Path("/run/uconsole-4g/nmea-device")
MAX = 8 * 1024 * 1024


def open_raw(dev):
    fd = os.open(dev, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
    a[2] &= ~(termios.PARENB | termios.CSTOPB)
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def rotate(fh):
    if fh.tell() < MAX:
        return fh
    fh.close()
    LOG.replace(LOG.with_suffix(".log.1"))
    return LOG.open("a")


def main():
    fh = LOG.open("a")
    if fh.tell() >= MAX:                     # restart after a long run
        rotate(fh)
        fh = LOG.open("a")
    fd = None
    dev = None
    while True:
        # the port is discovered at runtime; follow it if it changes (redial)
        want = STATE.read_text().strip() if STATE.exists() else None
        if want is None:
            time.sleep(5)
            continue
        if want != dev:
            if fd is not None:
                os.close(fd)
                fd = None
            try:
                fd = open_raw(want)
                dev = want
                fh.write(f"# {time.strftime('%Y-%m-%dT%H:%M:%S')} opened {dev}\n")
                fh.flush()
            except OSError as exc:
                fh.write(f"# {time.strftime('%Y-%m-%dT%H:%M:%S')} open {want}: {exc}\n")
                fh.flush()
                time.sleep(10)
                continue
        r, _, _ = select.select([fd], [], [], 5.0)
        if not r:
            continue
        try:
            data = os.read(fd, 8192)
        except OSError:
            os.close(fd)
            fd = None
            continue
        if not data:
            continue
        stamp = time.strftime("%Y-%m-%dT%H:%M:%S")
        for line in data.decode("ascii", "replace").replace("\r", "").split("\n"):
            if line.startswith("$"):
                # NULs and other control bytes do arrive on a glitchy line; they turn
                # the whole log into a binary file for grep/awk, so drop them.
                line = "".join(ch for ch in line if 32 <= ord(ch) < 127)
                fh.write(f"{stamp} {line}\n")
        fh.flush()
        fh = rotate(fh)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        pass
