#!/usr/bin/env python3
"""Start the SIM7600's GNSS engine and check that NMEA arrives on /dev/sim7600/nmea.

Things this modem does that the usual recipes miss:

* About 40-60 s after the module powers up it ends the NMEA output it has been
  producing since boot (empty sentences, engine off).  A session started before
  that moment dies with it: the port goes silent for good, ``AT+CGPS?`` keeps
  answering ``1,1``, ``AT+CGPS=0`` is accepted and ignored, and only a module
  power cycle clears it.  A session started afterwards streams normally.
  Measured 2026-11-25 on a key-cycled module: engine started 11, 11, 31 s after
  the AT port appeared -> silent at 46, 50, 56 s, wedged; started at 61 s -> fine;
  never started -> the port still went silent at 40 s, and a single AT+CGPS=1
  afterwards brought it back.  XTRA on or off made no difference.  So this
  script waits for that boot output to end before it starts the engine, and it
  keeps AT+CGPSAUTO at 0, because an auto-started session always predates it.
* NMEA flowing is not evidence that the engine runs: the boot output above, and
  a stopped engine, both produce empty GGA/RMC.  Silence is the abnormal state.
* The ports are the udev names /dev/sim7600/at and /dev/sim7600/nmea, which
  70-uconsole-4g.rules derives from the USB product id and interface number.
  This script used to probe every ttyUSB node (writing AT to each) and record a
  winner in a state file under /run/uconsole-4g; that record went stale on every
  re-enumeration, and the probing is gone with it.

GNSS is off after every modem power cycle, and the modem is power-cycled on
each boot and on every redial, so this runs after uconsole-4g-data.

Exit 0: engine running and NMEA flowing.  Exit 1: no AT port, or no NMEA after
the start.  Exit 2: wedged (engine on, port silent) - needs a module power cycle,
which uconsole-gnss-recover.service does.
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

# The boot-time NMEA output has ended by this module age in every measurement
# (40-60 s after the AT port appeared, the AT port ~5 s after enumeration), so
# past it there is nothing left to wait for.
BOOT_SETTLE_MAX = float(os.environ.get("GPS_BOOT_SETTLE_MAX", "150"))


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


def count_nmea(at_fd, seconds=6, backlog=2.0):
    """Sentences read from the NMEA port in a passive window (nothing is written to it).

    The first ``backlog`` seconds are discarded: while nobody has the port open the
    module keeps the last output it could not deliver, and hands it over on the next
    open.  On 2026-11-25 11:03:19 that backlog made a port that had been silent for
    90 s count as streaming; a second count six seconds later found nothing."""
    try:
        nfd = open_raw(NMEA_PORT)
    except OSError:
        return 0
    drain(nfd, backlog)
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


def module_age():
    """Seconds since the module enumerated: udev created the NMEA node then."""
    try:
        return time.time() - os.stat(os.path.realpath(NMEA_PORT)).st_ctime
    except OSError:
        return 0.0


def wait_boot_output_end(at_fd):
    """Block until the module has ended its boot-time NMEA output (see the module
    docstring), or is old enough that it must have.  Reads the NMEA port only."""
    try:
        nfd = os.open(NMEA_PORT, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
        tty.setraw(nfd)
    except OSError as exc:
        return f"cannot read {NMEA_PORT} ({exc}) - not waiting"
    seen = 0
    quiet_since = time.time()
    try:
        while True:
            age = module_age()
            if age >= BOOT_SETTLE_MAX:
                return f"module is {age:.0f} s old - boot output over ({seen} sentences seen)"
            r, _, _ = select.select([nfd, at_fd], [], [], 0.5)
            for fd in r:
                try:
                    data = os.read(fd, 8192)
                except OSError:
                    continue
                if fd == nfd and data:
                    seen += data.count(b"$")
                    quiet_since = time.time()
            # Silence after output = the event.  Silence with nothing seen = either the
            # output has not started yet (young module) or it ended before we looked.
            if time.time() - quiet_since >= 5 and (seen or age >= 75):
                return f"boot NMEA output ended at module age {age:.0f} s ({seen} sentences before it)"
    finally:
        os.close(nfd)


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
        auto = cmd(fd, "AT+CGPSAUTO?").strip().replace("\r", " ").replace("\n", " ")
        if "+CGPSAUTO: 1" in auto:
            # Persistent; an auto-started session begins before the boot event.
            print("CGPSAUTO=0 ->", cmd(fd, "AT+CGPSAUTO=0", 3.0).strip().split("\n")[-1])
        if "+CGPS: 1" in state:
            # Only a session that outlived the boot event is worth keeping.
            age = module_age()
            if age < BOOT_SETTLE_MAX:
                print(f"engine already on, module {age:.0f} s old - waiting out the boot event")
                drain(fd, BOOT_SETTLE_MAX - age)
            if not count_nmea(fd):
                print(f"WEDGED: engine reports on but {NMEA_PORT} is silent - needs a module"
                      " power cycle (uconsole-gnss-recover.service)", file=sys.stderr)
                return 2
            print("engine already running and streaming - leaving it alone")
        else:
            print(wait_boot_output_end(fd))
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
        age = module_age()
        if count and age < BOOT_SETTLE_MAX:
            # Confirm past the latest boot event we have measured, so a session that
            # is about to die is reported as wedged here rather than found later.
            print(f"{count} sentences; confirming once the module is {BOOT_SETTLE_MAX:.0f} s old"
                  f" (now {age:.0f} s)")
            drain(fd, BOOT_SETTLE_MAX - age)
            count = count_nmea(fd)
        if not count:
            wedged = "+CGPS: 1" in cmd(fd, "AT+CGPS?", 3.0)
            print(f"no NMEA sentences on {NMEA_PORT} ({os.path.realpath(NMEA_PORT)}) in 6 s"
                  + (" with the engine on: WEDGED" if wedged else ""), file=sys.stderr)
            return 2 if wedged else 1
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
