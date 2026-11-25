#!/bin/sh
# Print the tty gpsd should open.
#
# 0. an explicit override, /etc/uconsole-r01/gps-device - this is how a USB GNSS
#    receiver the udev rules do not recognise is selected.  The file holds one
#    stable device name, e.g. /dev/gnss-usb or a /dev/serial/by-id/ link.  It is
#    ignored when the node does not exist, so an unplugged receiver falls back
#    to the modem.
# 1. /dev/gnss-usb - an external USB GNSS receiver, named by udev
#    (70-uconsole-4g.rules).  It outranks the modem's receiver: it is the answer
#    when the internal one cannot hear (docs/13).
# 2. /dev/sim7600/nmea - the modem's NMEA port, named by udev from the USB
#    product id and interface number.
#
# The modem's AT port is never a candidate: gpsd holding it makes every AT
# exchange interleave with gpsd's own writes (traps #103).
set -u

override_file=/etc/uconsole-r01/gps-device
if [ -r "$override_file" ]; then
    override=$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$override_file" | head -1)
    # Reject what a stale test can leave behind: a pty (the self-test writes one)
    # or a virtual console.  /dev/pts/3 exists as a character device, so a bare
    # -c test is not enough - that mistake pointed gpsd at a pty on 2026-11-22.
    case "$override" in
        /dev/pts/*|/dev/tty[0-9]*|/dev/console|/dev/tty) override="" ;;
        # Never accept a kernel enumeration name (ttyUSB<n>, ttyACM<n>, ttyS<n>),
        # not even from an override file: it is a bus position, not a device.  A
        # stale one left by an experiment made gpsd hold the wrong port and report
        # 'stat() failed' on 2026-11-24.
        /dev/tty[A-Z]*) override="" ;;
    esac
    if [ -n "${override:-}" ] && [ -c "$override" ] && [ -r "$override" ]; then
        echo "$override"
        exit 0
    fi
fi

# --require-stream: answer the modem's port only when NMEA is flowing on it, so
# that gpsd cannot sit "active" on a silent port - the failure mode that made
# gpspipe time out and the panel report "no-stream" (2026-11-23 23:16).
require_stream=0
[ "${1:-}" = "--require-stream" ] && require_stream=1

usb=$(/bin/sh /usr/lib/uconsole-r01/gps-usb-scan.sh 2>/dev/null) || usb=""
if [ -n "$usb" ]; then
    echo "$usb"
    exit 0
fi

nmea=/dev/sim7600/nmea
[ -c "$nmea" ] || exit 1

# Passive: reads for up to 4.5 s and writes nothing to the port.  The first 1.5 s are
# discarded: an unread port hands over what the module buffered while nobody listened,
# and that backlog passed this check for a port that had been silent for 90 s
# (2026-11-25 11:03).
if [ "$require_stream" = 1 ] && ! /usr/bin/python3 - "$nmea" <<'PY'
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
end = time.time() + 1.5
while time.time() < end:
    if select.select([fd], [], [], 0.2)[0]:
        try:
            os.read(fd, 4096)
        except OSError:
            break
buf, end = b"", time.time() + 3
while time.time() < end and buf.count(b"$G") < 5:
    if select.select([fd], [], [], 0.2)[0]:
        try:
            buf += os.read(fd, 4096)
        except OSError:
            break
os.close(fd)
sys.exit(0 if buf.count(b"$G") >= 5 else 1)
PY
then
    exit 1
fi
echo "$nmea"
