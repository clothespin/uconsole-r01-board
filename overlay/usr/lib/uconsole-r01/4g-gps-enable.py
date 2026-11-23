#!/usr/bin/env python3
"""Start the SIM7600's GNSS engine and note which port its NMEA comes out on.

Two things this modem does that the usual recipes miss:

* ``AT+CGPS=1,1`` answers ERROR on this firmware - the engine is already on
  (``AT+CGPS?`` -> ``+CGPS: 1,1``) but it emits *nothing*.  What actually starts
  the stream is ``AT+CGPSINFOCFG=1,<mask>``: fix-interval 1 s, NMEA mask.
* The NMEA does not appear on the "NMEA" USB interface people expect
  (``/dev/ttyUSB1``, which stays silent).  It comes out on ``/dev/ttyUSB3`` on
  this build.  Rather than hard-code that, this script probes every ttyUSB node
  for ``$`` sentences after enabling and records the winner in
  ``/run/uconsole-4g/nmea-device`` for gpsd to read.

GNSS is off after every modem power cycle, and the modem is power-cycled on
each boot and on every redial, so this runs after uconsole-4g-data.
"""
import glob
import fcntl
import os
import pathlib
import select
import sys
import termios
import time
import tty

STATE = "/run/uconsole-4g/nmea-device"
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


STABLE_AT = "/dev/ttyUSB-at"
STABLE_NMEA = "/dev/ttyUSB-nmea"


def find_at_port():
    # The udev name is authoritative (bInterfaceNumber 02); the probe below is
    # only a fallback for a module whose layout differs.
    if os.path.exists(STABLE_AT):
        try:
            fd = open_raw(STABLE_AT)
            if "OK" in cmd(fd, "AT"):
                return STABLE_AT, fd
            os.close(fd)
        except OSError:
            pass
    for dev in sorted(glob.glob("/dev/ttyUSB*")):
        try:
            fd = open_raw(dev)
        except OSError:
            continue
        try:
            if "OK" in cmd(fd, "AT"):
                return dev, fd
        except OSError:
            pass
        os.close(fd)
    return None, None


def find_nmea_port(at_port, at_fd, seconds=6):
    # Prefer the named port, but never trust it blindly: a stale udev link or a
    # module that answers on a different interface would otherwise be recorded as
    # the NMEA source and every later reading would be garbage.
    candidates = [d for d in [STABLE_NMEA, STABLE_NMEA + "2"]
                  if d != at_port and os.path.exists(d)]
    candidates += [d for d in sorted(glob.glob("/dev/ttyUSB*"))
                   if d != at_port and d not in candidates]
    fds = {}
    for dev in candidates:
        try:
            fds[dev] = open_raw(dev)
        except OSError:
            continue
    got = {d: 0 for d in fds}
    end = time.time() + seconds
    while time.time() < end:
        watch = list(fds.values()) + [at_fd]
        r, _, _ = select.select(watch, [], [], 0.3)
        for fd in r:
            try:
                data = os.read(fd, 8192)
            except OSError:
                continue
            # The AT port also carries NMEA once CGPSINFOCFG is on; never pick it,
            # the dialer and gpsd both want it to stay clean. Just drain it.
            if fd == at_fd:
                continue
            if b"$GP" in data or b"$GN" in data:
                dev = [d for d, f in fds.items() if f == fd][0]
                got[dev] = got.get(dev, 0) + data.count(b"$GP") + data.count(b"$GN")
    for fd in fds.values():
        os.close(fd)
    best = max(got, key=got.get)
    return (best, got[best]) if got[best] else (None, 0)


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
        at_port, fd = find_at_port()
        if fd is not None or time.time() > deadline:
            break
        time.sleep(2)
    if fd is None:
        print("no AT port answered within 90 s - is the modem enumerated?", file=sys.stderr)
        return 1
    try:
        print(f"AT on {at_port}")
        os.mkdir("/run/uconsole-4g") if not os.path.isdir("/run/uconsole-4g") else None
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
        dev, count = find_nmea_port(at_port, fd)
        if dev is None:
            print("no NMEA sentences on any ttyUSB port", file=sys.stderr)
            return 1
        print(f"NMEA on {dev} ({count} sentences in the probe window)")
        # NMEA arriving is NOT evidence that the receiver works: with no antenna
        # (or a dead GNSS front end) the modem still emits $GPGGA with empty
        # fields and $GPRMC status V. Ask the modem what it can see.
        for q in ("AT+CGPSSTATUS", "AT+CGPSINFO", "AT+CGNSSINFO"):
            reply = cmd(fd, q, 1.5).strip().split("\n")
            print(f"  {q} -> {' | '.join(r for r in reply if r and not r.startswith('$'))}")
        with open(STATE, "w") as fh:
            fh.write(dev + "\n")
        return 0
    finally:
        os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
