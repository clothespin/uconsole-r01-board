#!/bin/sh
# Append one GNSS sample every 15 s to /var/log/gnss-watch.log.
#
#   ts  up  devnum  cgps  gsv  sats  bestCNo  fix
#
# devnum changes when the modem re-enumerates, so a reset is visible in the same
# timeline as the satellites.  Runs forever; nothing else needs to be running.
set -u
LOG=/var/log/gnss-watch.log
resolve() { /usr/bin/python3 /usr/lib/uconsole-r01/portfind.py "--$1" 2>/dev/null || true; }
NMEA=$(resolve nmea); [ -n "$NMEA" ] || NMEA=/dev/ttyUSB-nmea
AT=$(resolve at); [ -n "$AT" ] || AT=/dev/ttyUSB-at

sample() {
	cgps=$(timeout 6 python3 - "$AT" <<'PY' 2>/dev/null | tr -d '\r'
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
os.write(fd, b"AT+CGPS?\r")
buf, end = b"", time.time() + 3
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.1)
    if r:
        buf += os.read(fd, 4096)
for line in buf.decode("ascii", "replace").splitlines():
    if line.startswith("+CGPS:"):
        print(line[6:].strip())
        break
PY
)

	gsv=$(timeout 5 python3 - "$NMEA" <<'PY' 2>/dev/null
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
buf, end, sats, best, fix = b"", time.time() + 3, set(), 0.0, 0
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.2)
    if not r:
        continue
    buf += os.read(fd, 8192)
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        s = line.decode("ascii", "replace").replace("\r", "").replace("\x00", "")
        if "GSV" in s:
            p = s.split("*")[0].split(",")
            for i in range(1, len(p) - 1, 2):
                try:
                    sats.add(p[i]); best = max(best, float(p[i + 1]))
                except ValueError:
                    pass
        elif s.startswith("$GPGGA"):
            p = s.split(",")
            if len(p) > 7 and p[6] in ("1", "2"):
                fix = int(p[7]) if p[7].isdigit() else 1
print(len(sats), int(best), fix)
PY
)
	set -- ${gsv:-0 0 0}   # deliberate: three fields, split into $1 $2 $3
	[ $# -eq 3 ] || set -- 0 0 0
	devnum=$(cat /sys/bus/usb/devices/1-1.3/devnum 2>/dev/null || echo -)
	printf '%s %6.0f %s %s %s %s %s\n' "$(date -Is)" "$(cut -d. -f1 /proc/uptime)" \
		"$devnum" "${cgps:-?}" "${1}" "${2}" "${3}" >> "$LOG"
}

# One-off header: the state a freshly powered module reports, before anything
# else in the image gets to change it.
{
	printf '%s boot-header ' "$(date -Is)"
	for q in "AT+CGNSSMODE?" "AT+CGPSPMD?" "AT+CGPSNMEA?" "AT+CGPS?"; do
		printf '%s=%s ' "$q" "$(timeout 6 python3 - "$AT" "$q" <<'PYQ' 2>/dev/null | tr -d '\r'
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
os.write(fd, (sys.argv[2] + "\r").encode())
buf, end = b"", time.time() + 4
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.1)
    if r:
        buf += os.read(fd, 4096)
for line in buf.decode("ascii", "replace").splitlines():
    if line.startswith("+"):
        print(line.strip())
        break
PYQ
)"
	done
	printf '\n'
} >> "$LOG"

while :; do
	NMEA=$(resolve nmea); [ -n "$NMEA" ] || NMEA=/dev/ttyUSB-nmea
	AT=$(resolve at); [ -n "$AT" ] || AT=/dev/ttyUSB-at
	sample
	sleep 12
done
