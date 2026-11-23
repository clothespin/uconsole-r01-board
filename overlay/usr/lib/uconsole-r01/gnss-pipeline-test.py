#!/usr/bin/env python3
"""Prove the GNSS chain downstream of the receiver with a synthetic NMEA stream.

Runs on the board.  Creates a pty, feeds it eight seconds of believable NMEA
(6 satellites in view, 5 in use, a 3D fix), starts a private gpsd on that pty at
port 2950, and checks what gpsd reports.  Nothing of the real gpsd is touched
except that this needs port 2950 to be free.

    /usr/lib/uconsole-r01/gnss-pipeline-test.py      # exit 0 when the chain works
"""
import datetime
import json
import os
import pty
import select
import socket
import subprocess
import sys
import time

def free_port():
    """Ask the kernel for a port that nothing is listening on."""
    import socket as _s
    sock = _s.socket()
    sock.bind(("127.0.0.1", 0))
    port = sock.getsockname()[1]
    sock.close()
    return port
SATS = [  # prn, elevation, azimuth, cno(dB-Hz)
    (3, 52, 148, 44), (6, 45, 233, 41), (9, 38, 88, 35),
    (17, 30, 301, 33), (19, 22, 46, 29), (28, 15, 111, 0),
]
FIX = (37.861220, -122.271680)   # 3751.6732 N 12216.3008 W


def csum(body):
    c = 0
    for ch in body:
        c ^= ord(ch)
    return "%02X" % c


def sentence(body):
    return "$%s*%s" % (body, csum(body))


def stream(seconds=8, offset=0):
    """One second of sentences per iteration, in the order a receiver sends them."""
    out = []
    start = datetime.datetime.now(datetime.timezone.utc) - datetime.timedelta(seconds=offset)
    for sec in range(seconds):
        t = start + datetime.timedelta(seconds=sec)
        hhmmss = t.strftime("%H%M%S") + ".00"
        ddmmyy = t.strftime("%d%m%y")
        def ddmm(v):
            v = abs(v)
            deg = int(v)
            return "%.4f" % (deg * 100 + (v - deg) * 60)

        lat, lon = FIX
        dlat = ddmm(lat)
        dlon = ddmm(lon)
        ns = "N" if lat >= 0 else "S"
        ew = "E" if lon >= 0 else "W"
        used = [s[0] for s in SATS if s[3] > 0]
        out.append(sentence(
            "GPGGA,%s,%s,%s,%s,%s,1,%02d,1.1,18.3,M,-32.0,M,," % (
                hhmmss, dlat, ns, dlon, ew, len(used))))
        out.append(sentence(
            "GPRMC,%s,A,%s,%s,%s,%s,0.02,84.1,%s,,,A" % (
                hhmmss, dlat, ns, dlon, ew, ddmmyy)))
        prns = [str(u) for u in used] + [""] * (12 - len(used))
        out.append(sentence("GPGSA,A,3,%s,2.0,1.1,1.6" % ",".join(prns)))
        for chunk in (0, 1):
            part = SATS[chunk * 4:(chunk + 1) * 4]
            body = "GPGSV,2,%d,%02d" % (chunk + 1, len(SATS))
            for prn, el, az, cno in part:
                body += ",%02d,%02d,%03d,%02d" % (prn, el, az, cno)
            out.append(sentence(body))
    return ("\r\n".join(out) + "\r\n").encode()


def main():
    global PORT
    PORT = free_port()
    import socket as _sock
    srv = _sock.socket()
    srv.setsockopt(_sock.SOL_SOCKET, _sock.SO_REUSEADDR, 1)
    srv.bind(("127.0.0.1", 0))
    srv.listen(1)
    feed_port = srv.getsockname()[1]
    name = "tcp://127.0.0.1:%d" % feed_port
    print("nmea source: %s" % name)
    import threading
    stop = threading.Event()

    def feeder():
        """Keep one second of sentences arriving until the test ends."""
        srv.settimeout(20)
        try:
            conn, _ = srv.accept()
        except OSError:
            return
        conn.settimeout(20)
        sec = 0
        while not stop.is_set():
            for line in stream(1, offset=sec).split(b"\r\n"):
                if line:
                    try:
                        conn.sendall(line + b"\r\n")
                    except OSError:
                        return
                    time.sleep(0.05)
            sec += 1
            time.sleep(0.5)

    thread = threading.Thread(target=feeder, daemon=True)
    thread.start()
    print("feeding NMEA at 1 Hz on %s" % name)

    env = dict(os.environ, LC_ALL="C")
    gpsd = subprocess.Popen(["gpsd", "-N", "-n", "-G", "-S", str(PORT), name],
                            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, env=env)
    try:
        deadline = time.time() + 15
        while time.time() < deadline:
            try:
                s = socket.create_connection(("127.0.0.1", PORT), timeout=2)
                break
            except OSError:
                time.sleep(0.3)
        else:
            err = gpsd.stderr.read().decode(errors="replace")[:400]
            print("gpsd never listened: %s" % err)
            return 1

        s.sendall(b'?WATCH={"enable":true,"json":true}\n')
        s.settimeout(3)
        best, used, fixmode, tpv = 0, 0, 0, {}
        seen = []
        buf = b""
        end = time.time() + 10
        while time.time() < end:
            try:
                chunk = s.recv(65536)
            except socket.timeout:
                continue
            if not chunk:
                break
            buf += chunk
            while b"\n" in buf:
                line, buf = buf.split(b"\n", 1)
                try:
                    msg = json.loads(line)
                except ValueError:
                    continue
                if len(seen) < 6:
                    seen.append(json.dumps(msg)[:180])
                if msg.get("class") == "SKY":
                    sats = msg.get("satellites", [])
                    used = sum(1 for x in sats if x.get("used"))
                    best = max([x.get("ss", 0) for x in sats] or [0])
                elif msg.get("class") == "TPV":
                    tpv = msg
                    fixmode = msg.get("mode", 0)
            if used and fixmode >= 2:
                break

        for line in seen:
            print("  msg: %s" % line)
        print("gpsd reports: sats_in_use=%d best_cno=%d mode=%s lat=%s lon=%s" % (
            used, best, fixmode, tpv.get("lat"), tpv.get("lon")))
        ok = used >= 4 and best >= 30 and fixmode >= 2
        print("verdict: %s" % ("chain OK" if ok else "chain BROKEN"))
        return 0 if ok else 1
    finally:
        stop.set()
        gpsd.terminate()
        try:
            gpsd.wait(timeout=5)
        except subprocess.TimeoutExpired:
            gpsd.kill()
        srv.close()


if __name__ == "__main__":
    sys.exit(main())
