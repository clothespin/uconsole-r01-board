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
"""
import json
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


def log(msg):
    print(time.strftime("%H:%M:%S"), msg, flush=True)


def record(state, detail):
    """Append one line per reception sample; that is the evidence trail."""
    if state not in ("ok", "fix"):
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

    sats, best, mode, seen_sky, seen_any = [], 0, 0, False, False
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
            seen_sky = True
            for sat in obj.get("satellites", []):
                ss = sat.get("ss")
                if isinstance(ss, (int, float)) and ss > 0:
                    sats.append((sat.get("PRN"), ss))
                    best = max(best, ss)
        elif cls == "TPV":
            mode = obj.get("mode", mode)

    if not seen_any:
        # gpsd itself is not answering, or has no device: a different fault from
        # "receiver hears nothing", and the caller restarts it.
        return "no-stream", "gpsd is not reporting"
    if mode >= 2:
        return "fix", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz, fix mode {mode}"
    if best >= 30:
        return "ok", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz, no fix yet"
    return "no-sats", f"{len(sats)} sats with signal, best {best:.0f} dB-Hz (need >=30)"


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


def main():
    last_state, last_beat = None, 0.0
    dead_samples = 0
    samples = 0
    pathlib.Path("/run/uconsole-4g").mkdir(parents=True, exist_ok=True)

    while True:
        state, detail = gps_state()
        now = time.time()
        try:
            pathlib.Path(STATE).write_text(f"{state} {detail}\n")
        except OSError:
            pass

        if state in ("fix", "ok"):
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

        time.sleep(INTERVAL)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
