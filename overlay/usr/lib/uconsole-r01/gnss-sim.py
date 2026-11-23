#!/usr/bin/env python3
"""Emit a synthetic NMEA stream on a pty, so the measurement chain can be tested
with a receiver that definitely has satellites.

Why this exists: every GNSS reading in this project has been zero, and a
measurement path that has never once reported success is not evidence.  This
feeds gpsd (via /etc/uconsole-r01/gps-device) a stream that must make
`r01-gnss-gate` pass every gate.  If it does not, the gate is broken and the
zero readings are worthless.

    python3 gnss-sim.py [--seconds N]

prints the pty slave path on stdout, then writes 1 Hz NMEA until killed.
"""
import argparse
import os
import pty
import random
import sys
import time


def checksum(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return f"{body}*{c:02X}"


def nmea(body):
    return "$" + checksum(body) + "\r\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--seconds", type=int, default=0, help="0 = run forever")
    ap.add_argument("--lat", default="47.6205")
    ap.add_argument("--lon", default="-122.3493")
    args = ap.parse_args()

    master, slave = pty.openpty()
    print(os.ttyname(slave) if hasattr(os, "ttyname") else os.ttyname(slave), flush=True)

    sats = [(1, 45), (5, 41), (12, 38), (18, 33), (23, 29), (31, 26)]
    end = time.time() + args.seconds if args.seconds else None
    while end is None or time.time() < end:
        now = time.strftime("%H%M%S", time.gmtime())
        day = time.strftime("%d%m%y", time.gmtime())

        # GGA with a real fix: 12 sats, precise position
        os.write(master, nmea(
            f"GPGGA,{now},{args.lat},N,{args.lon},W,1,{len(sats):02d},0.9,"
            "56.0,M,-17.0,M,,").encode())

        # GSA + GSV carrying signal strengths, which is what the gate reads
        os.write(master, nmea("GPGSA,A,3,01,05,12,18,23,31,,,,,,1.7,0.9,1.4").encode())
        for i in range(0, len(sats), 4):
            chunk = sats[i:i + 4]
            body = f"GPGSV,{len(range(0, len(sats), 4))},{i // 4 + 1:02d},{len(sats):02d}"
            for prn, cno in chunk:
                body += f",{prn:02d},{random.randint(10, 70):02d},{random.randint(0, 359):03d},{cno}"
            os.write(master, nmea(body).encode())

        os.write(master, nmea(
            f"GPRMC,{now}.00,A,{args.lat},N,{args.lon},W,0.0,0.0,{day},,").encode())
        time.sleep(1.0)


if __name__ == "__main__":
    sys.exit(main())
