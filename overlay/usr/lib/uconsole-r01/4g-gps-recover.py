#!/usr/bin/env python3
"""Recover a wedged SIM7600 GNSS engine, or say that it is not wedged.

The wedge looks like this and nothing else:

    AT+CGPS?        -> +CGPS: 1,1      (session on, standalone)
    AT+CGPS=0       -> OK              (asked it to stop)
    AT+CGPS?        -> +CGPS: 1,1      (ignored: still "on")
    NMEA             -> empty GGA/RMC/GSA, no GSV, for hours

A healthy receiver that simply sees no sky answers the same queries with
``+CGPS: 0,1`` after the stop, and a restart works.  So the state change test is
the discriminator; GSV cannot be used because it is absent both when wedged and
when the sky is empty.

When the signature matches, nothing we can do from software clears it: AT+CFUN=1,1,
a RESET pulse, AT+CGPSDEL, a USB host-controller reload and the AT+CPOF + PWRKEY
power cycle (what ./4g-coldstart.sh does) were all tried on 2026-11-22 and all
left the engine answering ``1,1`` (docs/07-traps.md 106, docs/13).  Only removing
VBAT - a board power cycle - puts it back to ``0,1``.

For that reason this script is NOT scheduled: with the antenna receiving nothing,
every run would power-cycle the modem for no gain.  Run it by hand when reception
is expected to be possible.

Exit 0 if the receiver ends up healthy or was never wedged; 1 if it stayed wedged.
"""
import os
import re
import subprocess
import sys
import time

AT = "/usr/lib/uconsole-r01/at.sh"
COLDSTART = "/usr/lib/uconsole-r01/4g-coldstart.sh"
STATE_DIR = "/run/uconsole-4g"


def at(cmd, wait=3, tries=3):
    """Run one AT command, retrying when the port gives no answer at all.

    at.sh resolves the port itself (its probe can collide with another reader and
    come back empty), so a single silent call is not evidence that the modem is
    mute - retry before concluding anything.
    """
    seen = []
    for attempt in range(tries):
        try:
            out = subprocess.run([AT, cmd, str(wait)], capture_output=True, text=True,
                                 timeout=90)
            reply = (out.stdout or "").replace("\r", " ").replace("\n", " ").strip()
        except subprocess.TimeoutExpired:
            reply = ""
        if reply:
            return reply
        seen.append("")
        time.sleep(2)
    return ""


def cgps_state():
    """Return the two state fields, e.g. "1,1".  The reply is '+CGPS: 1,1', so the
    value is the token *after* '+CGPS:', not part of it."""
    reply = at("AT+CGPS?", 3)
    m = re.search(r"\+CGPS:\s*([0-9]\s*,\s*[0-9])", reply)
    if m:
        return m.group(1).replace(" ", "")
    return reply.strip()


def wedged():
    """True when the engine claims to be on but refuses to stop."""
    state = cgps_state()
    if "1," not in state + ",":
        return False, state, "not running"
    stop = at("AT+CGPS=0", 3)
    time.sleep(4)
    after = cgps_state()
    if after.startswith("1"):
        return True, after, stop
    # It stopped on request: healthy.  Start it again, honouring the 2-30 s rule.
    time.sleep(6)
    at("AT+CGPS=1", 6)
    return False, after, stop


def main():
    os.makedirs(STATE_DIR, exist_ok=True)
    is_wedged, state, stop_reply = wedged()
    stamp = time.strftime("%Y-%m-%d %H:%M:%S")
    line = f"{stamp} state={state} stop_reply={stop_reply!r} wedged={is_wedged}"
    print(line, flush=True)
    with open(os.path.join(STATE_DIR, "gnss-recovery"), "w") as fh:
        fh.write(line + "\n")
    if not is_wedged:
        return 0
    print("receiver is wedged: doing a true power cycle", flush=True)
    rc = subprocess.run([COLDSTART], timeout=180).returncode
    time.sleep(15)
    after = cgps_state()
    print(f"after coldstart rc={rc} state={after}", flush=True)
    if after.startswith("0"):
        at("AT+CGPS=1", 6)
        time.sleep(6)
        after = cgps_state()
        print(f"engine restart -> {after}", flush=True)
    return 0 if after.startswith("1") else 1


if __name__ == "__main__":
    sys.exit(main())
