#!/bin/bash
# Bring the SIM7600G-H data link up.
#
#  4g-data.sh start    wait for usb0 and its lease
#  4g-data.sh stop     record that the link was taken down
#  4g-data.sh status   print the current link state
#
# The module runs ClockworkPi's RNDIS firmware (USB id 1e0e:9011), so the link is
# plain Ethernet over USB: the module's own stack does PDP, NAT and dual-stack,
# and hands us an address by DHCPv4 + router advertisement.  Earlier revisions of
# this script drove QMI + a 464XLAT CLAT because the factory 9001 firmware gives
# an IPv6-only PDP with no NAT; none of that is needed in this personality and
# all of it is gone (see docs/12-4g-modem.md, "RNDIS").
set -euo pipefail

STATE=/run/uconsole-4g
NET=usb0
STATUS=$STATE/status

mkdir -p "$STATE"

log() { printf '4g-data: %s\n' "$*"; }

link_present() { [ -d "/sys/class/net/$NET" ]; }

# The module takes 30-60 s from power-on to enumerating, and systemd-networkd
# needs a moment after that to run DHCP.  Wait for an address rather than for the
# interface, because an interface without a lease is not a working link.
wait_for_link() {
    local i
    for i in $(seq 1 90); do
        # `ip -4 -brief` prints "usb0 UNKNOWN 192.168.225.26/24 metric 100" - no "inet"
        # token at all, so grepping for 'inet' in brief output never matches and the
        # unit sat in this loop until TimeoutStartSec killed it (2026-11-24: three
        # timeouts, restart counter 3).  The non-brief, one-line form does carry it.
        if link_present && ip -4 -o addr show dev "$NET" 2>/dev/null | grep -q ' inet '; then
            return 0
        fi
        sleep 2
    done
    log "no IPv4 lease on $NET after 180 s (module at 9011 and powered?)"
    return 1
}

write_status() {
    local v4 v6 gw
    v4=$(ip -4 -brief addr show dev "$NET" 2>/dev/null | awk '{print $3}' | head -1)
    v6=$(ip -6 -brief addr show dev "$NET" scope global 2>/dev/null | awk '{for(i=3;i<=NF;i++) if ($i ~ /:/) {print $i; exit}}')
    gw=$(ip -4 route show default dev "$NET" 2>/dev/null | awk '{print $3}' | head -1)
    {
        echo "mode=rndis"
        echo "state=up"
        echo "device=$NET"
        echo "address=${v4%/*}"
        echo "gateway=${gw:-none}"
        echo "ipv6=${v6%/*}"
        echo "updated=$(date -Is)"
    } > "$STATUS"
}

case "${1:-status}" in
start)
    rm -f "$STATE/stopped"
    wait_for_link
    write_status
    log "$NET $(ip -4 -brief addr show dev "$NET" | awk '{print $3}') via $(sed -n 's/^gateway=//p' "$STATUS")"
    ;;
stop)
    : > "$STATE/stopped"
    # Keep the file and mark it stopped: deleting it made "no status file" ambiguous -
    # it meant both "never configured" and "was up, now off" (2026-11-24, acceptance
    # could not tell why the file was missing).
    {
        echo "mode=none"
        echo "state=stopped"
        echo "device=$NET"
        echo "updated=$(date -Is)"
    } > "$STATUS"
    log "link recorded as stopped (the module keeps its own state)"
    ;;
status)
    if [ -f "$STATUS" ]; then cat "$STATUS"; else echo "no link recorded"; fi
    ip -brief addr show dev "$NET" 2>/dev/null || log "$NET absent"
    ;;
*)
    echo "usage: 4g-data.sh start|stop|status" >&2
    exit 2
    ;;
esac
