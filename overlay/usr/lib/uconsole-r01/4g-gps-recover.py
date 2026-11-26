#!/usr/bin/env python3
"""Bring a silent SIM7600 GNSS receiver back, without touching one that works.

Run by uconsole-gnss-recover.service, which uconsole-gnss-watch starts when gpsd has
reported nothing for several samples.  It decides from the NMEA port and never stops
a healthy engine:

  4G switched off (target inactive) -> nothing to do; somebody wanted it off
  module not on USB                 -> not a GNSS fault (uconsole-4g-power owns that)
  NMEA bytes on the port            -> the receiver is fine; restart gpsd
  silent, engine off (+CGPS: 0)     -> the module ended its boot-time output and nothing
                                       started a session after it; restart uconsole-4g-gps,
                                       which starts the engine and gives it the time
  silent, engine on  (+CGPS: 1)     -> wedged: the modem ended the session itself - at its
                                       boot event, or 3000 s after the start if nothing
                                       restarted it first (see 4g-gps-enable.py).  AT+CGPS=0 is
                                       ignored in that state; only a module power cycle clears it, so:
                                       stop uconsole-4g.target, key the module off, verify it
                                       left USB, start the target again.

History: the previous version tested the engine by stopping it (AT+CGPS=0) after ten
minutes without a fix, every 30 minutes.  On 2026-11-25 10:13:53 that discarded the one
satellite the receiver had been tracking for 20 minutes.  No reception is not a fault
this script acts on; silence is.

Power cycles back off 15, 30, 60 ... minutes (cap 4 h) while they keep failing.  The
record lives in /run/uconsole-4g/gnss-recover, so it survives the watcher restarts that a
cycle causes, and resets on reboot.

Exit 0 when NMEA flows at the end, 1 when it does not, 3 when skipped (rate limit, 4G off).
"""
import json
import os
import re
import select
import subprocess
import sys
import time
import tty

NMEA = "/dev/sim7600/nmea"
AT = "/usr/lib/uconsole-r01/at.sh"
POWER = "/usr/lib/uconsole-r01/4g-power.sh"
RECORD = "/run/uconsole-4g/gnss-recover"
BASE_INTERVAL = 900.0
MAX_INTERVAL = 4 * 3600.0


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def on_usb():
    out = subprocess.run(["lsusb"], capture_output=True, text=True).stdout
    return re.search(r"1e0e:9[0-9]{3}", out, re.I) is not None


def wait_usb(present, seconds):
    for _ in range(seconds):
        if on_usb() == present:
            return True
        time.sleep(1)
    return False


def nmea_bytes(seconds=8.0, backlog=2.0):
    """Bytes on the NMEA port in a passive window.  gpsd may hold the port too; a second
    reader takes some of the stream, but a streaming port still shows bytes here.
    The first ``backlog`` seconds are not counted: an unread port hands over the output
    the module buffered while nobody listened, which is no evidence of a live stream."""
    try:
        fd = os.open(NMEA, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
    except OSError:
        return 0
    try:
        tty.setraw(fd)
        got, start = 0, time.time()
        while time.time() < start + backlog + seconds:
            r, _, _ = select.select([fd], [], [], 0.5)
            if r:
                try:
                    data = os.read(fd, 4096)
                except BlockingIOError:
                    continue
                except OSError:
                    break
                if time.time() >= start + backlog:
                    got += len(data)
        return got
    finally:
        os.close(fd)


def at(cmd, wait=3):
    try:
        out = subprocess.run([AT, cmd, str(wait)], capture_output=True, text=True, timeout=60).stdout
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return " ".join((out or "").split())


def systemctl(*args, timeout=120):
    try:
        return subprocess.run(["systemctl", *args], capture_output=True, text=True,
                              timeout=timeout).returncode
    except subprocess.TimeoutExpired:
        return 124


def load():
    try:
        with open(RECORD) as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return {"last": 0.0, "failures": 0}


def save(rec):
    os.makedirs(os.path.dirname(RECORD), exist_ok=True)
    with open(RECORD, "w") as fh:
        json.dump(rec, fh)


def gpsd_sentences():
    """NMEA sentences gpsd relays within ~30 s; gpsd may still be in its start retry."""
    for _ in range(3):
        try:
            out = subprocess.run(["gpspipe", "-r", "-n", "20"], capture_output=True,
                                 text=True, timeout=30).stdout
        except (subprocess.TimeoutExpired, OSError):
            out = ""
        n = sum(1 for line in out.splitlines() if line.startswith("$"))
        if n:
            return n
        time.sleep(15)
    return 0


def power_cycle():
    log("stopping uconsole-4g.target")
    systemctl("stop", "uconsole-4g.target", timeout=180)
    # Stopping the target returns before the power unit's ExecStop (the key-off press)
    # has run; pressing here as well raced it on 2026-11-25 11:07 (two presses, one
    # 'Device or resource busy').  Stop the unit itself, which waits for the press.
    systemctl("stop", "uconsole-4g-power", timeout=120)
    if on_usb() and not wait_usb(False, 40):
        # ExecStop honours /run/uconsole-4g/keep-powered; a recovery has to remove power
        # regardless, so press the key itself - now that nothing else is pressing it.
        log("module still on USB after the power unit stopped - pressing the key here")
        subprocess.run([POWER, "off"], timeout=120)
    if not wait_usb(False, 60):
        log("module did not leave USB - cannot power-cycle it")
        return False
    log("module is off USB")
    time.sleep(5)
    log("starting uconsole-4g.target (the engine starts after the module's boot event)")
    systemctl("start", "uconsole-4g.target", timeout=780)
    return True


def main():
    state = subprocess.run(["systemctl", "is-active", "uconsole-4g.target"],
                           capture_output=True, text=True).stdout.strip()
    if state not in ("active", "activating"):
        log(f"uconsole-4g.target is {state or 'unknown'} - 4G is off, nothing to recover")
        return 3
    if not on_usb():
        log("module not on USB - not a GNSS fault, leaving it to uconsole-4g-power")
        return 1
    n = nmea_bytes()
    if n:
        log(f"NMEA flowing ({n} bytes in 8 s) - the receiver is fine; restarting gpsd")
        systemctl("restart", "gpsd")
        return 0
    reply = at("AT+CGPS?")
    log(f"NMEA port silent; AT+CGPS? -> {reply or 'no answer'}")
    if "+CGPS: 0" in reply:
        # Through the unit rather than a bare AT+CGPS=1: 4g-gps-enable.py also gives
        # the engine the time, and knows about the module's boot event.
        log("engine off - restarting uconsole-4g-gps to start it")
        rc = systemctl("restart", "uconsole-4g-gps", timeout=620)
        n = nmea_bytes()
        if n:
            log(f"NMEA back ({n} bytes in 8 s; uconsole-4g-gps restart exit {rc}) - restarting gpsd")
            systemctl("restart", "gpsd")
            return 0
        log(f"still silent after the start (uconsole-4g-gps restart exit {rc})")

    rec = load()
    interval = min(BASE_INTERVAL * 2 ** rec.get("failures", 0), MAX_INTERVAL)
    wait = rec.get("last", 0.0) + interval - time.time()
    if wait > 0:
        log(f"WEDGED, but a power cycle ran {time.time() - rec['last']:.0f} s ago; "
            f"next one allowed in {wait:.0f} s")
        return 3
    log("WEDGED (engine on, NMEA port silent) - power-cycling the module")
    rec["last"] = time.time()
    save(rec)
    ok = power_cycle()
    # uconsole-4g-gps is active only if the engine started after the boot event and the
    # stream was still there once the module was past it.  Then check end to end through
    # gpsd - reading the port here instead made gpsd refuse to start ("already opened by
    # another process", 2026-11-25 11:10:45).
    gps = subprocess.run(["systemctl", "is-active", "uconsole-4g-gps"],
                         capture_output=True, text=True).stdout.strip()
    n = gpsd_sentences() if ok and gps == "active" else 0
    ok = ok and gps == "active" and n > 0
    rec["failures"] = 0 if ok else rec.get("failures", 0) + 1
    save(rec)
    if ok:
        log(f"recovered: uconsole-4g-gps {gps}, gpsd relayed {n} NMEA sentences")
        return 0
    log(f"not recovered: uconsole-4g-gps {gps}, gpsd relayed {n} sentences; "
        f"{rec['failures']} failed cycle(s) in a row")
    return 1


if __name__ == "__main__":
    sys.exit(main())
