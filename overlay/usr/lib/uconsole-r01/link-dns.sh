#!/bin/sh
# Keep "which DNS server answers" consistent with "which interface is primary".
#
# Both links have a default route: the LAN (metric 10) and the cellular link
# (wwan0, metric 50, with clatd's IPv4 default at 2048).  systemd-resolved picks
# resolvers per link, and its own link preference is not the routing table, so
# without this the cellular DNS servers keep answering while Wi-Fi is up.  The
# operator runs split-horizon DNS on the LAN, so that is the wrong answer: on
# the LAN, the LAN's server must resolve LAN names.
#
# Rule: while any LAN default route exists, wwan0 is not a default-route link
# for DNS; otherwise it is.
set -eu

lan_up=0
for dev in wlan0 eth0; do
    if ip -4 route show default dev "$dev" 2>/dev/null | grep -q .; then
        lan_up=1
        resolvectl default-route "$dev" yes 2>/dev/null || true
    fi
done

if [ "$lan_up" -eq 1 ]; then
    want=no
else
    want=yes
fi

current=$(resolvectl show-link wwan0 2>/dev/null | awk '$1=="DefaultRoute:" {print $2}')
if [ "$current" != "$want" ]; then
    resolvectl default-route wwan0 "$want" 2>/dev/null || true
    logger -t uconsole-link-dns "wwan0 DefaultRoute ${current:-unknown} -> $want (lan_up=$lan_up)"
fi
