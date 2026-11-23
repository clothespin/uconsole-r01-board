#!/bin/sh
# Find a USB GNSS receiver, if one is attached.
#
# Prints the tty to use, or nothing.  Matching is deliberately conservative: a
# tty counts as a GNSS receiver when its USB vendor is a known GNSS vendor, or
# when the USB product string says GPS/GNSS.  Generic serial bridges (FTDI,
# Prolific, CH340) are excluded unless the product string names a GPS, because
# those chips are also used for the console cables and the modem's own ports.
set -u

KNOWN_VIDS="1546"      # u-blox
KNOWN_VIDS="$KNOWN_VIDS 091e"  # Garmin
KNOWN_VIDS="$KNOWN_VIDS 1d50"  # openmoko/open hardware GPS sticks

for dev in /dev/ttyACM* /dev/ttyUSB*; do
    [ -c "$dev" ] || continue
    base=$(basename "$dev")
    case "$base" in *-*) continue ;; esac   # skip our own udev aliases
    sys=/sys/class/tty/$base/device
    [ -e "$sys" ] || continue

    # walk up to the USB device node that carries idVendor
    node=$sys
    for _ in 1 2 3 4 5 6; do
        [ -f "$node/idVendor" ] && break
        node=$node/..
    done
    [ -f "$node/idVendor" ] || continue

    vid=$(cat "$node/idVendor")
    product=$(cat "$node/product" 2>/dev/null || echo "")

    for known in $KNOWN_VIDS; do
        if [ "$vid" = "$known" ]; then
            echo "$dev"
            exit 0
        fi
    done

    case "$product" in
        *[Gg][Pp][Ss]*|*[Gg][Nn][Ss][Ss]*|*[Uu]-[Bb][Ll][Oo][Xx]*)
            echo "$dev"
            exit 0
            ;;
    esac
done

exit 0
