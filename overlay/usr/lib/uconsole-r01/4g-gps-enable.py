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
* The module never tells its GNSS engine the time.  Measured 2026-11-25 in the
  firmware's own trace (DIAG F3 messages): GPS week 65535, time source 255 and
  no time estimate offered - at session start after a module power-up, after a
  successful XTRA download, after AT+CGPSCOLD, after AT+CHTPUPDATE, and with the
  modem clock (AT+CCLK) correct.  With an almanac for 30 of 32 satellites stored, the engine's list of
  usable satellites was empty and every constellation was in BLIND_SEARCH, an
  unassisted search.
  ``AT+CGPSXTRATIME=0,"YYYY/MM/DD,hh:mm:ss"`` (UTC, exactly two arguments; the
  SIMCom manuals do not document it) does give it one: week 2446, uncertainty
  6 s, source 2, accepted with the engine running or stopped.  It is refused
  with "Invalid parameter" while AT+CGPSXE is 0 or AT+CGPSXDAUTO is 1, so this
  script keeps them at 1 and 0.  The time comes from the system clock when NTP
  has set it, else from the modem's network time; with neither there is nothing
  to give, and uconsole-gnss-watch asks again (``--time``) until there is.
* XTRA orbit data cannot be delivered on this firmware (LE20B04SIM7600G22).
  AT+CGPSXD=0 answers ``+CGPSXD: 0`` and only stores the file in the module's
  file system; nothing hands it to the engine, with AT+CGPSXDAUTO 0 or 1, at
  download or at session start.  ``AT+CGPSXTRADATA?`` sends part 1 of 7 and then
  hangs the whole AT processor until the module is restarted.  So nothing here
  downloads it.  (docs/13-gps-gnss.md has the traces.)
* Assistance comes over SUPL, and only when the server is an IPv4 address.
  Unassisted, the engine runs a shallow blind search and has to decode each
  satellite's orbit off the air.  ``AT+CGPS=1,2`` (UE-based) makes the modem ask a
  SUPL server first.  The modem makes that request itself, over its own cellular
  data connection: nothing on the Linux side can carry it, Wi-Fi included (with
  Wi-Fi up and the modem's data context unable to reach the server, the request
  failed, 2026-11-26 09:50).  So assistance needs a SIM with data, and Linux's
  network is used only to look the server up.  Measured with the firmware trace: with
  ``AT+CGPSURL="<IPv4>:7276"`` it connected in 1.5 s and received 2.3 kB, the
  satellite list then carried elevation and azimuth for the real sky, the search
  went from BLIND_SEARCH to FIRST_SV with DEEP jobs, and satellites were tracked
  at 17-25 dB-Hz that the blind search never found.  With the server as a host
  name the modem's own resolver never produced a connection, and with an IPv6
  address its SYN never arrived.  So the name is resolved here, on Linux, and
  the modem is given the address.  Three more things about it, all measured:
  a changed AT+CGPSURL takes effect only after the module restarts (it kept
  using the old address), so this script restarts it once with AT+CRESET; the
  SUPL client uses the socket profile (AT+CSOCKSETPN, effective at once) and
  fails on a data context without an IPv4 address, so one that has an IPv4
  address is selected; and when the server cannot be reached the modem searches
  unassisted, so asking for assistance costs nothing.  GPS_SUPL_HOST= (empty)
  turns assistance off: SUPL tells the server which cell the modem is on.
* The modem ends the engine by itself 3000 s after AT+CGPS=1 (15 of 15 sessions
  on 2026-11-25/26, one timed to the second): the engine is switched off, no URC
  is sent, ``AT+CGPS?`` keeps answering ``1,x``, AT+CGPS=0 answers OK without
  effect and AT+CGPS=1 answers ERROR, until the module is power-cycled.  A
  session that is still alive can be stopped (URC ``+CGPS: 0``) and started
  again by AT, which keeps what the engine has learned.
* Stopping and starting does NOT reset that limit.  From 2026-11-26 12:27 to
  2026-11-27 05:54 UTC the session was restarted 19 times at about 2700 s, and
  18 times the engine still went silent 3000 s after the first start of that
  module session.  The one restart that held had the engine switched off at the
  instant an earlier start's 3000 s ran out, and a deliberate stop 30 s before
  that instant with the start 20 s after it held as well (2026-11-27 07:17:57
  UTC).  So this is treated as one timer: armed by the first start after a
  module boot or after its own expiry, not moved by later starts, harmless when
  it runs out with the engine off.  /run/uconsole-4g/gnss-session records when
  it is due, ``--restart`` near that time keeps the engine off until it has
  passed, and uconsole-gnss-watch calls ``--restart`` shortly before it.
* NMEA flowing is not evidence that the engine runs: the boot output above, and
  a stopped engine, both produce empty GGA/RMC.  Silence is the abnormal state.
* The ports are the udev names /dev/sim7600/at and /dev/sim7600/nmea, which
  70-uconsole-4g.rules derives from the USB product id and interface number.
  This script used to probe every ttyUSB node (writing AT to each) and record a
  winner in a state file under /run/uconsole-4g; that record went stale on every
  re-enumeration, and the probing is gone with it.

GNSS is off after every modem power cycle, and the modem is power-cycled on
each boot and on every redial, so this runs after uconsole-4g-data.

With ``--time`` it only gives the engine the time, if this module session has
not had it yet (exit 0: given now or earlier, 1: not possible yet).

With ``--restart`` it ends the running session and starts a new one (exit 0:
restarted, 1: no AT port, 2: the modem did not stop the session - the state
described above, 4: the SUPL server address changed, so the module has to
restart; restart this unit).  If the modem's limit is due within
GPS_LIMIT_HOLD_MAX seconds of the stop, the new session starts
GPS_LIMIT_CLEARANCE seconds after the due time instead of after the usual gap.

Exit 0: engine running and NMEA flowing.  Exit 1: no AT port, or no NMEA after
the start.  Exit 2: wedged (engine on, port silent) - needs a module power cycle,
which uconsole-gnss-recover.service does.
"""
import calendar
import fcntl
import os
import pathlib
import re
import select
import socket
import subprocess
import sys
import termios
import threading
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

# Assistance (SUPL).  An empty host starts the engine unassisted.
SUPL_HOST = os.environ.get("GPS_SUPL_HOST", "supl.google.com").strip()
SUPL_PORT = int(os.environ.get("GPS_SUPL_PORT", "7276"))
# AT manual 17.2.1: after a session is closed the module needs 2-30 s before the next.
STOP_START_GAP = float(os.environ.get("GPS_STOP_START_GAP", "30"))
# The modem's own limit on the engine (module docstring).  A restart that stops the engine
# less than LIMIT_HOLD_MAX seconds before the limit is due starts it again LIMIT_CLEARANCE
# seconds after the due time: measured with a stop 30 s before and a start 20 s after.
SESSION_LIMIT = float(os.environ.get("GPS_SESSION_LIMIT", "3000"))
LIMIT_HOLD_MAX = float(os.environ.get("GPS_LIMIT_HOLD_MAX", "120"))
LIMIT_CLEARANCE = float(os.environ.get("GPS_LIMIT_CLEARANCE", "15"))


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
# "<module session> <time given> <source>": which module session has the time.
TIME_RECORD = "/run/uconsole-4g/gnss-time"
# "<module session> <unix time of AT+CGPS=1> <mode> <unix time the modem's limit is due>":
# the running GNSS session.  A record without the fourth field was written before the due
# time was kept; its start is then taken as the start that armed the limit.
SESSION_RECORD = "/run/uconsole-4g/gnss-session"


def lines(reply):
    """The lines of an AT reply without NMEA sentences, which share the port."""
    return [ln.strip() for ln in reply.replace("\r", "\n").split("\n")
            if ln.strip() and not ln.strip().startswith("$")]


def said(reply):
    """An AT reply on one line, for the journal."""
    return " | ".join(lines(reply)) or "(no reply)"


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


_module_start = 0.0


def module_start():
    """When the module enumerated, in CLOCK_MONOTONIC seconds; 0.0 if it is absent.

    That is the moment udev set up the NMEA node (USEC_INITIALIZED), which also
    identifies the module session.  Not the node's ctime: gpsd's start moves it
    (measured 2026-11-25: 15:46:13 became 15:48:57, a second after gpsd started),
    which made a module of 160 s look newborn."""
    global _module_start
    if _module_start:
        return _module_start
    try:
        out = subprocess.run(["udevadm", "info", "-q", "property", "-n", NMEA_PORT],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        out = ""
    m = re.search(r"^USEC_INITIALIZED=(\d+)$", out, re.M)
    if m:
        _module_start = int(m.group(1)) / 1e6
    else:
        try:    # no udev record: the node's ctime is the next best thing
            since = time.time() - os.stat(os.path.realpath(NMEA_PORT)).st_ctime
            _module_start = time.clock_gettime(time.CLOCK_MONOTONIC) - since
        except OSError:
            return 0.0
    return _module_start


def module_age():
    """Seconds since the module enumerated."""
    start = module_start()
    return time.clock_gettime(time.CLOCK_MONOTONIC) - start if start else 0.0


def session_id():
    """Names this module session in TIME_RECORD: boot + enumeration time in microseconds."""
    start = module_start()
    if not start:
        return ""
    try:
        boot = pathlib.Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        boot = "?"
    return f"{boot}/{int(start * 1e6)}"


def time_given():
    """True if the engine of this module session has already been given the time."""
    try:
        return pathlib.Path(TIME_RECORD).read_text().split()[0] == session_id() != ""
    except (OSError, IndexError):
        return False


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


def utc_now(fd):
    """(struct_time in UTC, where it came from), or (None, why not).

    Only a clock that something has set counts: the engine is told this time is
    good to 3.5 s, and plans its search around it."""
    try:
        synced = subprocess.run(
            ["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
            capture_output=True, text=True, timeout=10).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        synced = ""
    if synced == "yes":
        return time.gmtime(), "system clock, NTP-synchronised"
    # Network time in the modem: +CCLK: "yy/MM/dd,hh:mm:ss+zz", local time, zz in
    # quarter hours.  Year 80 is the module's clock after it lost VBAT, not a time.
    m = re.search(r'\+CCLK: "(\d\d)/(\d\d)/(\d\d),(\d\d):(\d\d):(\d\d)([+-]\d\d)"',
                  cmd(fd, "AT+CCLK?", 2.0))
    if m:
        yy, mo, dd, hh, mi, ss, tz = (int(x) for x in m.groups())
        if 25 <= yy < 80:
            local = calendar.timegm((2000 + yy, mo, dd, hh, mi, ss))
            return time.gmtime(local - tz * 900), "modem clock (network time)"
    return None, "system clock is not NTP-synchronised and the modem clock is not set"


def give_time(fd):
    """Tell the GNSS engine what time it is (see the module docstring)."""
    for query, want, fix in (("AT+CGPSXE?", "+CGPSXE: 1", "AT+CGPSXE=1"),
                             ("AT+CGPSXDAUTO?", "+CGPSXDAUTO: 0", "AT+CGPSXDAUTO=0")):
        if want not in cmd(fd, query, 2.0):
            print(f"{fix} ->", cmd(fd, fix, 3.0).strip().split("\n")[-1])
    now, source = utc_now(fd)
    if now is None:
        print(f"warning: no time given to the GNSS engine: {source}", file=sys.stderr)
        return False
    stamp = time.strftime("%Y/%m/%d,%H:%M:%S", now)
    reply = cmd(fd, f'AT+CGPSXTRATIME=0,"{stamp}"', 4.0)
    last = [ln.strip() for ln in reply.splitlines() if ln.strip() and not ln.startswith("$")][-1:]
    if "OK" in last:
        print(f"time given to the GNSS engine: {stamp} UTC ({source})")
        try:
            record = pathlib.Path(TIME_RECORD)
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(f"{session_id()} {stamp} {source}\n")
        except OSError as exc:
            print(f"warning: cannot write {TIME_RECORD}: {exc}", file=sys.stderr)
        return True
    print(f"warning: the modem refused the time {stamp} UTC ({source}): {' '.join(last) or 'no reply'}",
          file=sys.stderr)
    return False


def is_v4(text):
    parts = text.split(".")
    return len(parts) == 4 and all(p.isdigit() and int(p) < 256 for p in parts)


def resolve_v4(host, seconds=8.0):
    """IPv4 addresses of ``host`` from this system's resolver; [] if it gives none in time.

    In a thread: getaddrinfo() has no timeout of its own, and the unit must not hang on
    a network that is not up."""
    found = []

    def work():
        try:
            for info in socket.getaddrinfo(host, None, socket.AF_INET, socket.SOCK_STREAM):
                if info[4][0] not in found:
                    found.append(info[4][0])
        except OSError:
            pass

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(seconds)
    return list(found)


def answers(addr, seconds=4.0):
    """True if a TCP connection to the SUPL port succeeds from here.  Only evidence that
    the address is a live server: the modem reaches it over its own data context."""
    try:
        socket.create_connection((addr, SUPL_PORT), timeout=seconds).close()
        return True
    except OSError:
        return False


def supl_server(stored):
    """(IPv4 address the modem should use or None, why, settled).

    ``stored`` is what AT+CGPSURL holds.  A stored address is kept while it is still one
    of the host's addresses or still answers: replacing it costs a module restart, and
    the name can resolve to a different address each time.  ``settled`` is False while
    the name could not be resolved here, so the caller can ask again later."""
    host, _, port = stored.rpartition(":")
    have = host if is_v4(host) and port == str(SUPL_PORT) else ""
    if is_v4(SUPL_HOST):
        return SUPL_HOST, "configured as an address", True
    found = resolve_v4(SUPL_HOST)
    if have and (have in found or answers(have)):
        return have, "the stored address is still good", True
    if not found:
        return (have or None), f"{SUPL_HOST} does not resolve here yet", False
    for addr in found:
        if answers(addr):
            return addr, f"{SUPL_HOST} resolves to it and it answers", True
    return found[0], f"{SUPL_HOST} resolves to it", True


def configure_assistance(fd, apply=True):
    """Point the modem's SUPL client at an address it can reach.

    Returns (restart, settled).  AT+CGPSURL is read when the module starts (measured: with
    a new address written it kept connecting to the old one), and the same is assumed of
    AT+CGPSSSL and AT+CGPSIPV6, so ``restart`` says the module has to restart for what was
    written - or, with ``apply`` False, for what would be written.  ``settled`` is False
    while the host name could not be resolved here."""
    if not SUPL_HOST:
        return False, True
    restart = False
    m = re.search(r'\+CGPSURL: "([^"]*)"', cmd(fd, "AT+CGPSURL?", 3.0))
    stored = m.group(1) if m else ""
    addr, why, settled = supl_server(stored)
    if addr is None:
        print(f"assistance: no SUPL server address ({why})", file=sys.stderr)
    elif stored != f"{addr}:{SUPL_PORT}":
        if not apply:
            return True, settled
        reply = cmd(fd, f'AT+CGPSURL="{addr}:{SUPL_PORT}"', 4.0)
        print(f'assistance: SUPL server {addr}:{SUPL_PORT} ({why}; was "{stored}") -> {said(reply)}')
        restart = "OK" in lines(reply)
    if not apply:
        return False, settled
    if "+CGPSSSL: 0" not in cmd(fd, "AT+CGPSSSL?", 3.0):
        # 7276 is the server's plain-TCP port; 1 needs a certificate loaded into the module.
        print("AT+CGPSSSL=0 ->", said(cmd(fd, "AT+CGPSSSL=0", 3.0)))
        restart = True
    # With an IPv6 server set the modem brought its data path up for IPv6 and its
    # connection never reached the server (traces of 2026-11-25 14:09 and 2026-11-26
    # 08:54).  A module that never had one set answers ERROR to the query.
    m = re.search(r'\+CGPSIPV6: "[^"]*",(\d+)', cmd(fd, "AT+CGPSIPV6?", 3.0))
    if m and m.group(1) != "0":
        print('AT+CGPSIPV6="::",0 ->', said(cmd(fd, 'AT+CGPSIPV6="::",0', 3.0)))
        restart = True
    return restart, settled


def ipv4_contexts(fd):
    """PDP contexts that have an IPv4 address now.  AT+CGPADDR prints ``cid,addr[,addr]``
    with an IPv6 address as sixteen dotted numbers."""
    out = []
    for m in re.finditer(r"\+CGPADDR: (\d+),([0-9.,]+)", cmd(fd, "AT+CGPADDR", 4.0)):
        if any(is_v4(a) and a != "0.0.0.0" for a in m.group(2).split(",")):
            out.append(int(m.group(1)))
    return out


def choose_socket_profile(fd, wait=20.0):
    """Give the SUPL client a data context that has an IPv4 address.

    It uses the socket profile (AT+CSOCKSETPN; a change is effective at once).  Measured
    2026-11-26 on a network whose first context is IPv6-only: profile 1 -> communication
    failure, the dual-stack context 6 -> connected.  IMS and emergency contexts are never
    chosen.  The contexts come up some seconds after the module, hence the short wait."""
    if not SUPL_HOST:
        return
    m = re.search(r"\+CSOCKSETPN: (\d+)", cmd(fd, "AT+CSOCKSETPN?", 3.0))
    current = int(m.group(1)) if m else 0
    deadline = time.time() + wait
    while True:
        have = ipv4_contexts(fd)
        if current in have:
            return
        if have or time.time() >= deadline:
            break
        time.sleep(4)
    apn = {int(c): a.lower() for c, a in
           re.findall(r'\+CGDCONT: (\d+),"[^"]*","([^"]*)"', cmd(fd, "AT+CGDCONT?", 4.0))}
    usable = [c for c in have if apn.get(c, "") not in ("ims", "sos")]
    if not usable:
        print(f"assistance: no data context shows an IPv4 address yet; keeping socket profile {current}")
        return
    print(f"AT+CSOCKSETPN={usable[0]} (profile {current} has no IPv4 address) ->",
          said(cmd(fd, f"AT+CSOCKSETPN={usable[0]}", 3.0)))


def reset_module(fd):
    """Restart the module with AT+CRESET and wait for its AT port; the new fd, or None."""
    global _module_start
    print("restarting the module: it reads the SUPL server setting when it starts (AT+CRESET)")
    try:
        os.write(fd, b"AT+CRESET\r")
    except OSError:
        pass
    time.sleep(1)
    os.close(fd)
    deadline = time.time() + 45
    while os.path.exists(AT_PORT) and time.time() < deadline:
        time.sleep(1)
    if os.path.exists(AT_PORT):
        print("warning: the module did not restart; the new server applies from its next start",
              file=sys.stderr)
    deadline = time.time() + 150
    while time.time() < deadline:
        _module_start = 0.0     # a new enumeration is a new module session
        new = open_at()
        if new is not None:
            return new
        time.sleep(2)
    return None


def session_known():
    """True if the running session was started by this script in this module session."""
    try:
        return pathlib.Path(SESSION_RECORD).read_text().split()[0] == session_id() != ""
    except (OSError, IndexError):
        return False


def recorded_due():
    """When the modem's limit on the engine is due, from the record of this module session;
    None if there is no such record."""
    try:
        fields = pathlib.Path(SESSION_RECORD).read_text().split()
        if fields[0] != session_id() or not fields[0]:
            return None
        return float(fields[3]) if len(fields) > 3 else float(fields[1]) + SESSION_LIMIT
    except (OSError, IndexError, ValueError):
        return None


def limit_due(start):
    """When the modem will end the engine, for a session started at ``start``.

    The limit runs from the start that armed it and a later start does not move it
    (module docstring): while the recorded due time is still ahead it stands, and only a
    start after it - or in a new module session - arms the limit again."""
    due = recorded_due()
    return due if due is not None and start < due else start + SESSION_LIMIT


def start_engine(fd):
    """Start a session: assisted (UE-based) when a SUPL host is set, plain otherwise or
    when the modem refuses the assisted form.  Records when it started and when the
    modem's limit is due."""
    mode = "1,2" if SUPL_HOST else "1"
    # The time before the command: the modem arms its limit somewhere between here and the
    # reply, and the earlier value errs towards stopping the engine too early, not too late.
    asked = time.time()
    reply = cmd(fd, f"AT+CGPS={mode}", 8.0)
    print(f"CGPS={mode} ->", said(reply))
    if mode != "1" and "OK" not in lines(reply):
        mode = "1"
        asked = time.time()
        reply = cmd(fd, "AT+CGPS=1", 6.0)
        print("CGPS=1 ->", said(reply))
    if "OK" in lines(reply):
        try:
            due = limit_due(asked)      # read before the record is replaced
            record = pathlib.Path(SESSION_RECORD)
            record.parent.mkdir(parents=True, exist_ok=True)
            record.write_text(f"{session_id()} {int(asked)} {mode} {int(due)}\n")
        except OSError as exc:
            print(f"warning: cannot write {SESSION_RECORD}: {exc}", file=sys.stderr)
    time.sleep(5)   # let it start searching before configuring it


def restart_session(fd):
    """End the live session and start a new one, keeping what the engine has learned.

    0 = restarted; 2 = the modem did not stop the session (it had already ended it itself:
    see the module docstring) and only a module power cycle helps; 4 = the SUPL server
    address has to change, which needs a module restart - the caller restarts the unit."""
    if "+CGPS: 1" in cmd(fd, "AT+CGPS?", 3.0):
        print("CGPS=0 ->", said(cmd(fd, "AT+CGPS=0", 8.0)))
        deadline = time.time() + 20
        while "+CGPS: 0" not in cmd(fd, "AT+CGPS?", 3.0):
            if time.time() > deadline:
                print("WEDGED: the modem accepted AT+CGPS=0 and still reports the engine on - "
                      "needs a module power cycle (uconsole-gnss-recover.service)", file=sys.stderr)
                return 2
            time.sleep(2)
    stopped = time.time()
    restart, _ = configure_assistance(fd, apply=False)
    if restart:
        print("the SUPL server address has to change, which needs a module restart: "
              "restart uconsole-4g-gps")
        return 4
    choose_socket_profile(fd, wait=0.0)
    start_at = stopped + STOP_START_GAP
    due = recorded_due()
    if due is not None and 0 <= due - stopped <= LIMIT_HOLD_MAX:
        # The modem's limit runs out while the engine is off, which is the only way a
        # restart outlives it (module docstring): wait it out before starting again.
        print(f"the modem's limit is due {due - stopped:.0f} s after the stop - starting again "
              f"{LIMIT_CLEARANCE:.0f} s after it")
        start_at = max(start_at, due + LIMIT_CLEARANCE)
    time.sleep(max(0.0, start_at - time.time()))
    start_engine(fd)
    return 0


def fresh_start(fd):
    """Settle the assistance settings, restart the module if they changed, wait for its boot
    output to end and start a session.  Returns the AT fd in use (a restart replaces it),
    or None if the module did not come back."""
    # The server setting is read when the module starts, so settle it first: a restart
    # is cheapest now, before the wait for the boot event.
    restart, settled = configure_assistance(fd)
    if restart:
        fd = reset_module(fd)
        if fd is None:
            return None
    print(wait_boot_output_end(fd))
    if not settled:
        # No name service at the first attempt: the cellular link was not up yet.
        restart, settled = configure_assistance(fd)
        if restart:
            fd = reset_module(fd)
            if fd is None:
                return None
            print(wait_boot_output_end(fd))
    choose_socket_profile(fd)
    start_engine(fd)
    return fd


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


def time_only():
    """--time: give the engine the time if this module session has not had it."""
    if time_given():
        return 0
    lock = take_at_lock()  # noqa: F841 - held until exit
    fd = open_at()
    if fd is None:
        print(f"{AT_PORT} does not answer - module off?", file=sys.stderr)
        return 1
    try:
        return 0 if give_time(fd) else 1
    finally:
        os.close(fd)


def restart_only():
    """--restart: end the running session and start a new one (see restart_session)."""
    lock = take_at_lock(60)  # noqa: F841 - held until exit
    fd = open_at()
    if fd is None:
        print(f"{AT_PORT} does not answer - module off?", file=sys.stderr)
        return 1
    try:
        rc = restart_session(fd)
        if rc:
            return rc
        print(f"CGPSINFOCFG=1,{MASK} ->", said(cmd(fd, f"AT+CGPSINFOCFG=1,{MASK}", 3.0)))
        give_time(fd)
        return 0
    finally:
        os.close(fd)


def main():
    if sys.argv[1:] == ["--time"]:
        return time_only()
    if sys.argv[1:] == ["--restart"]:
        return restart_only()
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
        auto = cmd(fd, "AT+CGPSAUTO?").strip().replace("\r", " ").replace("\n", " ")
        if "+CGPSAUTO: 1" in auto:
            # Persistent; an auto-started session begins before the boot event.
            print("CGPSAUTO=0 ->", cmd(fd, "AT+CGPSAUTO=0", 3.0).strip().split("\n")[-1])
        fresh = True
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
            if session_known():
                print("engine already running and streaming - leaving it alone")
                fresh = False
            else:
                # It may be unassisted, and nothing records when it armed the modem's limit:
                # the due time written after this restart assumes the limit is armed now.
                # If the engine dies earlier than that, uconsole-gnss-recover deals with it.
                # A live session stops and starts cleanly (module docstring).
                print("engine running, but not started here - restarting the session")
                rc = restart_session(fd)
                if rc == 2:
                    return 2
                fresh = rc == 4     # stopped, and the module has to restart for a new server
        if fresh:
            fd = fresh_start(fd)
            if fd is None:
                print(f"{AT_PORT} did not come back after the module restart", file=sys.stderr)
                return 1
        state = cmd(fd, "AT+CGPS?", 3.0).strip().replace("\r", " ").replace("\n", " ")
        print("CGPS? ->", state)
        if "+CGPS: 1," not in state:
            print("warning: receiver did not report +CGPS: 1,x - it may not be searching",
                  file=sys.stderr)
        print(f"CGPSINFOCFG=1,{MASK} ->", cmd(fd, f"AT+CGPSINFOCFG=1,{MASK}", 3.0).strip().split("\n")[-1])
        # Every start, and also for an engine found running: it costs one command,
        # and without assistance the engine has nothing else to plan its search with.
        give_time(fd)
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
        if fd is not None:
            os.close(fd)


if __name__ == "__main__":
    sys.exit(main())
