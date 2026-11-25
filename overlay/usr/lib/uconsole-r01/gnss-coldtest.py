#!/usr/bin/env python3
"""One-shot GNSS experiment: stop the session, wait, cold start, watch the raw
CNo URC for 20 s.  Written for systemd-run so a dropped SSH does not abort it.
Result goes to stdout -> journal, and to /var/log/gnss-coldtest.log.
"""
import os
import select
import termios
import time
import tty

LOG = open("/var/log/gnss-coldtest.log", "w", buffering=1)


def say(*a):
    line = " ".join(str(x) for x in a)
    print(line, flush=True)
    LOG.write(line + "\n")


def raw(dev):
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def ask(fd, cmd, wait=3.0):
    os.write(fd, (cmd + "\r").encode())
    buf, end = b"", time.time() + wait
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if r:
            buf += os.read(fd, 4096)
    out = [l.strip() for l in buf.decode("ascii", "replace").replace("\x00", "").splitlines()
           if l.strip() and not l.startswith("$")]
    return " | ".join(l for l in out if l != cmd)


def main():
    fd = raw("/dev/sim7600/at")
    say("CGPS?    ->", ask(fd, "AT+CGPS?"))
    say("CGPS=0   ->", ask(fd, "AT+CGPS=0", 6))
    say("CGPS?    ->", ask(fd, "AT+CGPS?"))
    say("waiting 30 s per manual")
    time.sleep(30)
    say("CGPSCOLD ->", ask(fd, "AT+CGPSCOLD", 6))
    say("CGPS?    ->", ask(fd, "AT+CGPS?"))
    say("FTM=1    ->", ask(fd, "AT+CGPSFTM=1", 2))

    buf, end, n, snrs, sample = b"", time.time() + 20, 0, {}, []
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.5)
        if not r:
            continue
        buf += os.read(fd, 8192)
        while b"\n" in buf:
            line, buf = buf.split(b"\n", 1)
            s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
            if "GSV" not in s:
                continue
            n += 1
            parts = s.split(",")
            if len(parts) > 2:
                for i in range(1, len(parts) - 1, 2):
                    try:
                        snrs[parts[i]] = max(snrs.get(parts[i], 0.0), float(parts[i + 1]))
                    except (ValueError, IndexError):
                        pass
                if len(sample) < 3:
                    sample.append(s)
    best = max(snrs.values()) if snrs else 0
    say(f"20 s after cold start: URCs={n} sats={len(snrs)} best_CNo={best}")
    for s in sample:
        say("   ", s)
    say("FTM=0    ->", ask(fd, "AT+CGPSFTM=0", 2))
    say("CGPS=1   ->", ask(fd, "AT+CGPS=1", 6))
    say("CGPS?    ->", ask(fd, "AT+CGPS?"))
    say("done")


if __name__ == "__main__":
    main()
