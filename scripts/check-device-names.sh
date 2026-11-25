#!/bin/sh
# Fail if anything this repo ships addresses a modem or GNSS port by a kernel enumeration name.
#
#   scripts/check-device-names.sh [DIR]      # DIR defaults to this repo's overlay/
#
# /dev/ttyUSB<n> and /dev/ttyACM<n> are bus positions handed out in bind order: the SIM7600's
# functions have moved between them on re-enumerations and on the 9001 -> 9011 personality change,
# and hours of measurements were taken on the wrong port (AGENTS.md, "Device nodes get a name we
# chose").  The names to use are the udev links of overlay/etc/udev/rules.d/70-uconsole-4g.rules:
# /dev/sim7600/{at,nmea,modem,diag,audio} and /dev/gnss-usb.
#
# Also refused: the pre-2026-11-25 links (ttyUSB-at, ttyUSB-nmea, ...), which keyed on the interface
# number alone and pointed at the wrong functions under 1e0e:9011, and the probing helpers that
# second-guessed them (portfind.py, the /run/uconsole-4g/nmea-device record).
set -eu
dir=${1:-$(cd "$(dirname "$0")/.." && pwd)/overlay}
pattern='/dev/tty(USB|ACM)|ttyUSB-[a-z]|nmea-device|portfind'
if hits=$(grep -rnIE "$pattern" "$dir"); then
	echo "check-device-names: enumeration-order or retired device names under $dir:" >&2
	printf '%s\n' "$hits" >&2
	exit 1
fi
echo "check-device-names: no enumeration-order device names under $dir"
