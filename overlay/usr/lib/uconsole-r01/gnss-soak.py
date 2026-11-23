#!/usr/bin/env python3
"""Soak logger: is GNSS reception intermittent, or simply absent?

Every minute, subscribes to gpsd for a short window and appends one CSV row:

    epoch,iso,sky_reports,sats_seen,sats_with_signal,best_snr,tpv_mode,frames

Why: every test so far has been a 2-3 minute snapshot that found nothing.  A
few single-satellite sightings, each shortly after a cold start, hint at
duty-cycled or very weak reception rather than a dead input.  A multi-hour
series separates "never" from "rarely, in bursts".

Gpsd is the single reader of the NMEA port (two readers on one tty split the
stream - measured: a second reader on /dev/ttyUSB-nmea saw 0 sentences while
gpsd received the full stream).  So this tool talks to gpsd's control socket
instead of opening the device.
"""
import json
import pathlib
import subprocess
import socket
import sys
import time
import datetime

HOST, PORT = "127.0.0.1", 2947
CSV = pathlib.Path("/var/log/gnss-soak.csv")
WINDOW = 20      # seconds of gpsd data per sample
INTERVAL = 60    # seconds between samples


def stream():
    """Yield gpsd JSON messages forever, reconnecting when gpsd restarts.

    A 20 s sample once a minute misses two thirds of the sky, and the one real
    sighting we have (06:26:03, three satellites) lasted a single second.  This
    keeps the subscription open and buckets a minute at a time, so a momentary
    burst still lands in the log.
    """
    while True:
        try:
            with socket.create_connection((HOST, PORT), timeout=5) as sock:
                sock.sendall(b'?WATCH={"enable":true,"json":true};\n')
                # A blocking recv would stall the whole logger whenever the
                # receiver goes quiet - exactly the case the log exists to show.
                sock.settimeout(5.0)
                buf = b""
                while True:
                    try:
                        chunk = sock.recv(65536)
                    except socket.timeout:
                        yield None
                        continue
                    if not chunk:
                        raise OSError("gpsd closed the socket")
                    buf += chunk
                    while b"\n" in buf:
                        line, buf = buf.split(b"\n", 1)
                        if line.startswith(b"{"):
                            try:
                                yield json.loads(line)
                            except ValueError:
                                pass
        except OSError as exc:
            print(f"gnss-soak: gpsd unavailable ({exc})", flush=True)
            time.sleep(10)
            # Keep the row clock running while gpsd is away: otherwise the log
            # simply stops during an outage, which looks identical to "nothing
            # to report" and hides the outage (and the self-restart below never
            # gets a chance to fire).
            yield None


def main():
    if not CSV.exists() or CSV.stat().st_size == 0:
        CSV.write_text("epoch,iso,sky_reports,sats_seen,sats_with_signal,best_snr,tpv_mode,frames\n")
    print(f"gnss-soak: gpsd={HOST}:{PORT} continuous, one row per minute, csv={CSV}", flush=True)

    bucket_end = time.time() + INTERVAL
    sky = frames = 0
    sats, with_signal = set(), set()
    best = mode = 0

    blind_streak = 0
    last_restart = 0.0
    prev_sats = 0

    for msg in stream():
        if msg is None:
            if time.time() < bucket_end:
                continue
            # silence must still produce a row (with frames=0, and the BLIND
            # marker below), otherwise a dead receiver leaves the log empty
            cls = None
        else:
            cls = msg.get("class")
        if cls == "SKY":
            sky += 1
            for sat in msg.get("satellites", []):
                key = (sat.get("gnssid"), sat.get("svid"))
                sats.add(key)
                ss = sat.get("ss")
                if isinstance(ss, (int, float)) and ss > 0:
                    with_signal.add(key)
                    best = max(best, int(ss))
        elif cls == "TPV":
            frames += 1
            if msg.get("mode"):
                mode = msg["mode"]
        elif cls is not None:
            frames += 1

        if time.time() >= bucket_end:
            now = datetime.datetime.now().astimezone()
            row = "%d,%s,%d,%d,%d,%d,%d,%d" % (
                int(now.timestamp()), now.isoformat(timespec="seconds"),
                sky, len(sats), len(with_signal), best, mode, frames)
            with CSV.open("a") as fh:
                fh.write(row + "\n")
            if with_signal or best:
                print(f"gnss-soak: HEARD {row}", flush=True)
                blind_streak = 0
                # First satellites after silence: put it where a human looking at
                # the console will see it, not just in a CSV.
                if prev_sats == 0:
                    try:
                        subprocess.run(
                            ["wall", f"GNSS: hearing {len(with_signal)} satellite(s), "
                                     f"best {best:.0f} dB-Hz"],
                            check=False, timeout=5)
                    except (OSError, subprocess.SubprocessError):
                        pass
            elif frames < 5:
                # Three blind minutes in a row means gpsd is wedged rather than
                # idle (seen 2026-11-22 08:33: the modem was fine, gpsd had
                # stopped delivering).  Restart it, but at most hourly, so a
                # genuinely absent modem cannot turn into a restart loop.
                blind_streak += 1
                if blind_streak >= 3 and time.time() - last_restart > 3600:
                    last_restart = time.time()
                    print("gnss-soak: gpsd wedged for "
                          f"{blind_streak} minutes, restarting it", flush=True)
                    subprocess.run(["systemctl", "restart", "gpsd"],
                                   check=False)
                    blind_streak = 0
                # Under five messages a minute gpsd is not carrying the stream at
                # all: it is pointed at a dead node, or the modem is gone.  (The
                # threshold used to be 30, which misfired on genuinely slow but
                # live streams - measured as low as 9/min - and would have
                # restarted a perfectly healthy gpsd.)
                # A row like that says "no data", not "no satellites", and has
                # to be discarded rather than counted as a negative observation.
                print(f"gnss-soak: BLIND {row} (gpsd not delivering a stream)", flush=True)
            prev_sats = len(with_signal)
            bucket_end = time.time() + INTERVAL
            sky = frames = 0
            sats, with_signal = set(), set()
            best = mode = 0
    return 0


if __name__ == "__main__":
    sys.exit(main())
