#!/bin/sh
# Print the tty gpsd should open.
#
# 0. an explicit override, /etc/uconsole-r01/gps-device - this is how a USB GNSS
#    receiver is selected: the modem's receiver cannot be repaired from software,
#    so the fallback is a real antenna path on a USB device.  The file holds one
#    device node, e.g. /dev/ttyACM0 or /dev/ttyUSB-gps.  It is ignored when the
#    node does not exist, so an unplugged receiver falls back to the modem.
# 1. portfind.py, when it can prove a NMEA stream is present (it prefers a port
#    emitting GSV, the only sentence that carries satellites).
# 2. /dev/ttyUSB-nmea - the udev name for USB interface 04, a NMEA mirror by
#    construction.
#
# Interface 02 is never acceptable: that is the AT port, and gpsd holding it
# makes every AT probe interleave with gpsd's own writes (traps #103).
set -u

override_file=/etc/uconsole-r01/gps-device
if [ -r "$override_file" ]; then
    override=$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$override_file" | head -1)
    # Reject what a stale test can leave behind: a pty (the self-test writes one)
    # or a virtual console.  /dev/pts/3 exists as a character device, so a bare
    # -c test is not enough - that mistake pointed gpsd at a pty on 2026-11-22.
    case "$override" in
        /dev/pts/*|/dev/tty[0-9]*|/dev/console|/dev/tty) override="" ;;
    esac
    if [ -n "${override:-}" ] && [ -c "$override" ] && [ -r "$override" ]; then
        echo "$override"
        exit 0
    fi
fi

candidate=$(/usr/bin/python3 /usr/lib/uconsole-r01/portfind.py --nmea 2>/dev/null) || candidate=""

# 0b. a USB GNSS receiver outranks the modem's internal receiver: it is the
# answer when the internal one cannot hear (docs/13).
usb=$(/bin/sh /usr/lib/uconsole-r01/gps-usb-scan.sh 2>/dev/null) || usb=""
if [ -n "$usb" ]; then
    echo "$usb"
    exit 0
fi

case "$candidate" in
    ""|/dev/ttyUSB-at|/dev/ttyUSB2) ;;
    *) if [ -r "$candidate" ]; then
           echo "$candidate"
           exit 0
       fi ;;
esac

# Interface 03 is the one that carries NMEA on this firmware (04 and 01 are silent,
# measured 2026-11-22 07:31).  The udev names are kept as a second choice.
for cand in /dev/ttyUSB-modem /dev/ttyUSB-nmea /dev/ttyUSB3; do
    [ -c "$cand" ] && { echo "$cand"; exit 0; }
done
echo /dev/ttyUSB3
