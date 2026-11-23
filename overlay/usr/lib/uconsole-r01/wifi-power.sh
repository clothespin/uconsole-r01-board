#!/bin/sh
# Apply the configured Wi-Fi power-save mode to wlan0.
#
#   /etc/uconsole-r01/wifi-power   "on" (default) or "off"
#
# "on" is brcmfmac's own default and keeps the radio duty-cycled: better battery,
# a little latency jitter.  "off" is the interactive setting.  Edit the file and
# `systemctl restart uconsole-wifi-power` to switch; nothing else reads it.
set -u

CONF=/etc/uconsole-r01/wifi-power
IFACE=wlan0

mode=on
[ -r "$CONF" ] && mode=$(sed -e 's/#.*//' -e 's/[[:space:]]//g' "$CONF" | head -1)
case "$mode" in
    on|off) ;;
    *) echo "wifi-power: invalid mode '$mode' in $CONF (expected on or off)" >&2; exit 1 ;;
esac

# The interface appears asynchronously after iwd/networkd start.
i=0
while [ ! -e "/sys/class/net/$IFACE" ]; do
    i=$((i + 1))
    [ "$i" -gt 30 ] && { echo "wifi-power: $IFACE did not appear within 30 s" >&2; exit 1; }
    sleep 1
done

ip link set "$IFACE" up 2>/dev/null || true
iw dev "$IFACE" set power_save "$mode" || { echo "wifi-power: iw set power_save $mode failed" >&2; exit 1; }
echo "wifi-power: $IFACE power_save=$mode ($(iw dev $IFACE get power_save 2>&1))"
