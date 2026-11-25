#!/usr/bin/env python3
"""Start the SIM7600's GNSS engine and check that NMEA arrives on /dev/sim7600/nmea.

Two things this modem does that the usual recipes miss:

* ``AT+CGPS=1,1`` answers ERROR on this firmware - the engine is already on
  (``AT+CGPS?`` -> ``+CGPS: 1,1``) but it emits *nothing*.  What actually starts
  the stream is ``AT+CGPSINFOCFG=1,<mask>``: fix-interval 1 s, NMEA mask.
* The ports are the udev names /dev/sim7600/at and /dev/sim7600/nmea, which
  70-uconsole-4g.rules derives from the USB product id and interface number.
  This script used to probe every ttyUSB node (writing AT to each) and record a
  winner in a state file under /run/uconsole-4g; that record went stale on every
  re-enumeration, and the probing is gone with it.

GNSS is off after every modem power cycle, and the modem is power-cycled on
each boot and on every redial, so this runs after uconsole-4g-data.
"""
import fcntl
import os
import pathlib
import select
import sys
import termios
import time
import tty

# NMEA mask: GGA,RMC,GSV,GSA,VTG,PQXFI,GLGSV,GNGSA,GNGNS,GAGSV,BDGSA,BDGSV
# (AT manual 17.2.16).  The default 255 omits the BeiDou and Galileo satellite
# sentences, and a receiver that hears only BeiDou GEO satellites would then look
# completely deaf on this stream - that mattered enough to enable every bit.
MASK = 198143


def open_raw(dev):
    fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    a = termios.tcgetattr(fd)
    a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
    a[2] &= ~(termios.PARENB | termios.CSTOPB)
    a[4] = a[5] = termios.B115200
    termios.tcsetattr(fd, termios.TCSANOW, a)
    return fd


def drain(fd, seconds):
    buf = b""
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.2)
        if r:
            try:
                buf += os.read(fd, 8192)
            except OSError:
                break
    return buf


def cmd(fd, text, timeout=1.5):
    os.write(fd, text.encode() + b"\r")
    buf = b""
    end = time.time() + timeout
    while time.time() < end:
        r, _, _ = select.select([fd], [], [], 0.1)
        if not r:
            continue
        try:
            buf += os.read(fd, 4096)
        except OSError:
            break
        if buf.rstrip().endswith((b"OK", b"ERROR")):
            break
    return buf.decode(errors="replace")


# udev names (70-uconsole-4g.rules): USB product id + interface number, never ttyUSB<n>.
AT_PORT = "/dev/sim7600/at"
NMEA_PORT = "/dev/sim7600/nmea"


def open_at():
    """The AT port, once it exists and answers; (None) while the module is still enumerating."""
    if not os.path.exists(AT_PORT):
        return None
    try:
        fd = open_raw(AT_PORT)
    except OSError:
        return None
    try:
        if "OK" in cmd(fd, "AT"):
            return fd
    except OSError:
        pass
    os.close(fd)
    return None


def count_nmea(at_fd, seconds=6):
    """Sentences read from the NMEA port in a passive window (nothing is written to it)."""
    try:
        nfd = open_raw(NMEA_PORT)
    except OSError:
        return 0
    got = 0
    end = time.time() + seconds
    while time.time() < end:
        r, _, _ = select.select([nfd, at_fd], [], [], 0.3)
        for fd in r:
            try:
                data = os.read(fd, 8192)
            except OSError:
                continue
            # The AT port also carries NMEA once CGPSINFOCFG is on; drain it so the
            # next AT reply is not buried, but count only the NMEA port.
            if fd == nfd:
                got += data.count(b"$GP") + data.count(b"$GN")
    os.close(nfd)
    return got


def take_at_lock(seconds=20):
    """Serialise with at.sh and anything else that speaks AT on the modem."""
    run_dir = pathlib.Path("/run/lock")
    run_dir.mkdir(exist_ok=True)
    fh = open(run_dir / "uconsole-4g-at.lock", "w")
    deadline = time.time() + seconds
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except OSError:
            if time.time() > deadline:
                raise SystemExit("gps-enable: AT port stayed busy")
            time.sleep(0.2)


def main():
    lock = take_at_lock()  # noqa: F841 - held until exit
    # The unit is ordered after uconsole-4g-data, but that guarantee is only as good as the
    # power unit: on 2026-11-23 22:57 the power unit was restarted underneath, data was
    # cancelled with "dependency", and this unit then found no port and failed - leaving a
    # red line in the login panel for the rest of the boot.  Wait for the port instead.
    deadline = time.time() + float(os.environ.get("GPS_AT_WAIT", "90"))
    while True:
        fd = open_at()
        if fd is not None or time.time() > deadline:
            break
        time.sleep(2)
    if fd is None:
        print(f"{AT_PORT} did not answer within 90 s - module off, or not in the 1e0e:9011 personality?",
              file=sys.stderr)
        return 1
    try:
        print(f"AT on {AT_PORT} ({os.path.realpath(AT_PORT)})")
        state = cmd(fd, "AT+CGPS?").strip().replace("\r", " ").replace("\n", " ")
        print("CGPS? ->", state)
        # Start the engine only if it is not already running, and never as a
        # stop/start pair.  AT manual 17.2.1: after closing a session the module
        # needs 2-30 s before the engine can be started again, because it may
        # still be demodulating; issuing CGPS=0 immediately followed by CGPS=1 is
        # the one sequence we have seen accompany a wedged receiver (2026-11-21).
        if "+CGPS: 1" in state:
            print("engine already running - leaving it alone")
        else:
            print("CGPS=1 ->", cmd(fd, "AT+CGPS=1", 6.0).strip().replace("\n", " "))
            time.sleep(5)   # let it start searching before configuring it
        state = cmd(fd, "AT+CGPS?", 3.0).strip().replace("\r", " ").replace("\n", " ")
        print("CGPS? ->", state)
        if "+CGPS: 1,1" not in state:
            print("warning: receiver did not report +CGPS: 1,1 - it may not be searching",
                  file=sys.stderr)
        print(f"CGPSINFOCFG=1,{MASK} ->", cmd(fd, f"AT+CGPSINFOCFG=1,{MASK}", 3.0).strip().split("\n")[-1])
        # XTRA/AGPS: with a marginal antenna, assisted ephemeris at least removes
        # the long search tail (manual 17.2.13/17.2.15; needs the APN, i.e. the
        # data link, and quietly does nothing when it is down).
        for c in ("AT+CGPSXE=1", "AT+CGPSXDAUTO=1"):
            print(f"{c} ->", cmd(fd, c, 2.0).strip().split("\n")[-1])
        count = count_nmea(fd)
        if not count:
            print(f"no NMEA sentences on {NMEA_PORT} ({os.path.realpath(NMEA_PORT)}) in 6 s",
                  file=sys.stderr)
            return 1
        print(f"NMEA on {NMEA_PORT} ({os.path.realpath(NMEA_PORT)}): {count} sentences in 6 s")
        # NMEA arriving is NOT evidence that the receiver works: with no antenna
        # (or a dead GNSS front end) the modem still emits $GPGGA with empty
        # fields and $GPRMC status V. Ask the modem what it can see.
        for q in ("AT+CGPSSTATUS", "AT+CGPSINFO", "AT+CGNSSINFO"):
            reply = cmd(fd, q, 1.5).strip().split("\n")
            print(f"  {q} -> {' | '.join(r for r in reply if r and not r.startswith('$'))}")
        return 0
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
