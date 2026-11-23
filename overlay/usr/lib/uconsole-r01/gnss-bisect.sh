#!/bin/sh
# Bisect which of our own operations stops GNSS reception.
#
#   systemd-run --unit=gnss-bisect --collect /bin/sh /usr/lib/uconsole-r01/gnss-bisect.sh
# Log: /var/log/gnss-bisect.log
#
# Reception is sampled from plain NMEA (GSV) only - no FTM, no CGPS writes - so
# the act of measuring cannot change the state being measured.
set -u
LOG=/var/log/gnss-bisect.log
resolve() { /usr/bin/python3 /usr/lib/uconsole-r01/portfind.py "--$1" 2>/dev/null || true; }
NMEA=$(resolve nmea); [ -n "$NMEA" ] || NMEA=/dev/ttyUSB-nmea

say() { echo "$(date -Is) $*" | tee -a "$LOG" >&2; }

sample() { # sample <label> <seconds>
	timeout "$(( $2 + 8 ))" python3 - "$NMEA" "$2" <<'PY' 2>&1 | tee -a "$LOG"
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
secs = float(sys.argv[2])
buf, end, sats, gsv, fix = b"", time.time() + secs, {}, 0, ""
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.5)
    if not r:
        continue
    try:
        buf += os.read(fd, 8192)
    except OSError:
        break
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
        if "GSV" in s:
            gsv += 1
            p = s.split("*")[0].split(",")
            for i in range(1, len(p) - 1, 2):
                try:
                    sats[p[i]] = max(sats.get(p[i], 0.0), float(p[i + 1]))
                except (ValueError, IndexError):
                    pass
        elif s.startswith("$GPGGA") and len(s.split(",")) > 7:
            f = s.split(",")[6]
            if f in ("1", "2"):
                fix = f
best = max(sats.values()) if sats else 0
print(f"    sats={len(sats)} bestCNo={best} gsv_lines={gsv} fix={fix or 'none'}")
PY
}

say "=== gnss bisect $(date -Is) boot=$(cat /proc/sys/kernel/random/boot_id) ==="
say "step 0: as found after power-up"
sample found 20

say "step 1: our GNSS enable unit (CGPS=0, CGPS=1, CGPSINFOCFG)"
systemctl restart uconsole-4g-gps >>"$LOG" 2>&1
sleep 15
sample after-gps-unit 20

say "step 2: our data unit (QMI dial)"
systemctl restart uconsole-4g-data >>"$LOG" 2>&1
sleep 25
sample after-data-unit 20

say "step 3: the watchdog's reset (AT+CFUN=1,1)"
timeout 20 python3 - <<'PY' >>"$LOG" 2>&1
import os, select, termios, time, tty
fd = os.open("/dev/ttyUSB-at", os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
os.write(fd, b"AT+CFUN=1,1\r")
time.sleep(3)
print("CFUN=1,1 sent")
PY
sleep 45
sample after-cfun-reset 20

say "=== done ==="
