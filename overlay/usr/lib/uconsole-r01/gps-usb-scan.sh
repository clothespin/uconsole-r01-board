#!/bin/sh
# Print the tty of an external USB GNSS receiver, or nothing.
#
# The matching (known GNSS vendors, the CP210x bridge, or a product string naming a GPS) is done
# once, by udev, in /etc/udev/rules.d/70-uconsole-4g.rules, which names the receiver /dev/gnss-usb.
# This used to walk every ttyACM and ttyUSB node itself; enumeration-order names are not used
# anywhere any more (AGENTS.md, "Device nodes get a name we chose").
set -u

[ -c /dev/gnss-usb ] && echo /dev/gnss-usb
exit 0
