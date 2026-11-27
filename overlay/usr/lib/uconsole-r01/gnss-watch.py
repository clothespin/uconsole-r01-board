#!/usr/bin/env python3
"""GNSS supervision: one process, watching gpsd instead of the serial port.

Why not read the tty directly: gpsd owns the NMEA port and refuses to start when
something else already has it ("SER: <port> already opened by another
process"), and two readers of one NMEA stream interleave and lose sentences.
gpsd is therefore the single consumer, and everything else asks it — which is
what this does, via `gpspipe -w`.

Writes the state to /run/uconsole-4g/gnss-state and logs changes and a heartbeat to
the journal.  It acts on one symptom only: gpsd reporting nothing at all.  After a
gpsd restart has not helped it starts uconsole-gnss-recover.service, which looks at
the NMEA port and power-cycles the module only if the engine is wedged.

The module does not tell its GNSS engine the time, so uconsole-4g-gps does when it
starts the engine (4g-gps-enable.py).  If no trustworthy clock existed at that moment -
no network yet - this asks again every few minutes until the engine has it.

It never acts on "no satellites": with this antenna the first satellite can take ten
minutes, and the old escalation (stop the engine after ten quiet minutes, every 30)
threw away a satellite tracked for 20 minutes on 2026-11-25 10:13:53.

The modem ends the GNSS engine by itself 3000 s after the start that armed its limit and
cannot start it again until it is power-cycled (4g-gps-enable.py has the measurements).
Restarting the session earlier does not help - that was tried at 2700 s, 19 times, and 18
times the engine died on schedule anyway.  What holds is having the engine switched off at
the moment the limit runs out, so this calls ``4g-gps-enable.py --restart`` GNSS_RENEW_LEAD
seconds (30) before the due time in /run/uconsole-4g/gnss-session, and that keeps the engine
off until the limit has passed.  It costs about 50 s without a stream every 50 minutes, and
the restart also fetches fresh assistance data.
"""
import json
import os
import pathlib
import subprocess
import sys
import time

STATE = "/run/uconsole-4g/gnss-state"
# Every sample that has satellites in it is appended here, with a timestamp, so
# a reception window is on record even if nobody is watching the journal.
RECORD = "/var/log/gnss.log"
RECOVER_UNIT = "uconsole-gnss-recover.service"
RECOVER_AT = 3            # silent samples before recovery (a gpsd restart comes at 2)
RECOVER_EVERY = 10        # ...and again every this many silent samples; the unit rate-limits cycles
INTERVAL = 60.0
GIVE_TIME = ["/usr/bin/python3", "/usr/lib/uconsole-r01/4g-gps-enable.py", "--time"]
TIME_EVERY = 5            # samples between checks; it does nothing once the engine has the time
SAMPLE = 12               # gpspipe -n: reports to read before deciding
HEARTBEAT = 300.0
# "<module session> <unix time of the start> <mode> <unix time the modem's limit is due>",
# written by 4g-gps-enable.py.  Without the fourth field the limit is taken as 3000 s after
# the start.
SESSION = "/run/uconsole-4g/gnss-session"
# Stop the engine this long before the limit is due; 0 switches the renewal off.
RENEW_LEAD = float(os.environ.get("GNSS_RENEW_LEAD", "30"))
RENEW = ["/usr/bin/python3", "/usr/lib/uconsole-r01/4g-gps-enable.py", "--restart"]
# A sample can take this long (gpspipe 25 s, a time check 60 s).  Within this distance of
# the renewal the loop stops sampling and waits for it, so the stop cannot land late.
SAMPLE_BUDGET = 90.0


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def record(state, detail):
    """Append one line per reception sample; that is the evidence trail."""
    if state not in ("ok", "fix", "weak"):
        return
    try:
        with open(RECORD, "a") as fh:
            fh.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + f"{state} {detail}\n")
    except OSError:
        pass


def gps_state():
    """Ask gpsd what it can see. Returns (state, detail)."""
    try:
        out = subprocess.run(["gpspipe", "-w", "-n", str(SAMPLE)],
                             capture_output=True, text=True, timeout=25)
    except (subprocess.TimeoutExpired, OSError) as exc:
        return "no-stream", f"gpspipe: {exc}"

    sats, mode, seen_any = {}, 0, False
    for line in out.stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        cls = obj.get("class")
        if cls in ("TPV", "SKY", "DEVICES"):
            seen_any = True
        if cls == "SKY":
            # One entry per satellite: the sample holds several SKY reports, and counting
            # each report made four tracked satellites read as eight (2026-11-26).
            for sat in obj.get("satellites", []):
                ss = sat.get("ss")
                if isinstance(ss, (int, float)) and ss > 0:
                    key = (sat.get("gnssid"), sat.get("PRN"))
                    sats[key] = max(sats.get(key, 0), ss)
        elif cls == "TPV":
            mode = obj.get("mode", mode)
    best = max(sats.values(), default=0)

    if not seen_any:
        # gpsd itself is not answering, or has no device: a different fault from
        # "receiver hears nothing", and the caller restarts it.
        return "no-stream", "gpsd is not reporting"
    if mode >= 2:
        return "fix", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz, fix mode {mode}"
    if best >= 30:
        return "ok", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz, no fix yet"
    if sats:
        # Tracked, but below what a fix normally takes: an antenna or sky-view matter.
        return "weak", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz, no fix yet"
    return "no-sats", "0 sats with signal"


def request_recovery(reason):
    # --no-block: the recovery may stop this very unit (it restarts the 4G target), so
    # it runs in its own unit and this process must not wait for it.
    try:
        subprocess.run(["systemctl", "start", "--no-block", RECOVER_UNIT], timeout=30)
        log(f"started {RECOVER_UNIT} ({reason})")
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"could not start {RECOVER_UNIT}: {exc}")


def restart_gpsd(reason):
    try:
        subprocess.run(["systemctl", "restart", "gpsd"], timeout=60)
        log(f"restarted gpsd ({reason})")
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"gpsd restart failed: {exc}")


def give_time():
    """4g-gps-enable.py --time: silent and without an AT command if this module session has it."""
    try:
        out = subprocess.run(GIVE_TIME, capture_output=True, text=True, timeout=60)
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"time for the GNSS engine: {exc}")
        return False
    said = " ".join((out.stdout + out.stderr).split())
    if said:
        log(said)


def limit_due():
    """Unix time at which the modem will end the running engine, None if not on record."""
    try:
        fields = pathlib.Path(SESSION).read_text().split()
        return float(fields[3]) if len(fields) > 3 else float(fields[1]) + 3000.0
    except (OSError, IndexError, ValueError):
        return None


def renewal_in(now, due, done_for):
    """Seconds from ``now`` until the session has to be renewed, None if there is nothing to do.

    Nothing to do: no due time on record, the renewal switched off, this due time already
    acted on (a restart that failed is not repeated - the record still shows the old due
    time, and the silent-stream path below takes over), or the limit already in the past
    (the engine is then dead or the record stale, and stopping it now would change nothing)."""
    if due is None or RENEW_LEAD <= 0 or due == done_for or now >= due:
        return None
    return max(0.0, due - RENEW_LEAD - now)


def renew_session(due):
    """Restart the session by AT so that the engine is off when the modem's limit runs out."""
    log(f"the modem's limit on this session is due in {due - time.time():.0f} s - "
        "restarting the session across it")
    try:
        out = subprocess.run(RENEW, capture_output=True, text=True, timeout=180)
    except (subprocess.TimeoutExpired, OSError) as exc:
        log(f"session restart: {exc}")
        return
    told = " ".join((out.stdout + out.stderr).split())
    log(f"session restart exit {out.returncode}: {told[-300:]}")
    if out.returncode == 4:
        # The SUPL server address changed; the module has to restart for it, which the
        # unit does.  --no-block: that restart takes minutes and may replace the tty.
        try:
            subprocess.run(["systemctl", "restart", "--no-block", "uconsole-4g-gps"], timeout=30)
            log("restarted uconsole-4g-gps for the new SUPL server address")
        except (subprocess.TimeoutExpired, OSError) as exc:
            log(f"could not restart uconsole-4g-gps: {exc}")


def main():
    last_state, last_beat = None, 0.0
    dead_samples = 0
    samples = 0
    renewed_for = None
    pathlib.Path(STATE).parent.mkdir(parents=True, exist_ok=True)

    while True:
        due = limit_due()
        wait = renewal_in(time.time(), due, renewed_for)
        if wait is not None and wait <= SAMPLE_BUDGET:
            time.sleep(wait)
            renewed_for = due
            renew_session(due)
        state, detail = gps_state()
        now = time.time()
        try:
            pathlib.Path(STATE).write_text(f"{state} {detail}\n")
        except OSError:
            pass

        if state in ("fix", "ok", "weak"):
            if state != last_state or time.time() - last_beat > HEARTBEAT:
                record(state, detail)
        # Only with a stream: a silent port is the recovery's business, and the
        # module may be about to be power-cycled.
        if state != "no-stream" and samples % TIME_EVERY == 0:
            give_time()
        samples += 1
        if state == "no-stream":
            dead_samples += 1
            if dead_samples == 2:
                # A gpsd holding a node that a re-enumeration replaced also goes quiet;
                # restarting it is cheap, so try that first.
                restart_gpsd(f"{dead_samples} samples without a report")
            elif dead_samples >= RECOVER_AT and (dead_samples - RECOVER_AT) % RECOVER_EVERY == 0:
                request_recovery(f"{dead_samples} samples without a report")
        else:
            dead_samples = 0

        if state != last_state:
            log(f"state={state} {detail}")
            last_state, last_beat = state, now
        elif now - last_beat > HEARTBEAT:
            log(f"state={state} (heartbeat) {detail}")
            last_beat = now

        # Never sleep past the renewal: the stop has to land before the limit is due.
        wait = renewal_in(time.time(), limit_due(), renewed_for)
        time.sleep(INTERVAL if wait is None else min(INTERVAL, wait))


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
