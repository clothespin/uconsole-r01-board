#!/bin/sh
# ExecStartPre for clatd: remove state left behind by a previous run.
#
# clatd is not idempotent: if it died after installing its policy rule, the next
# start aborts with "RTNETLINK answers: File exists" and the service enters a
# restart loop that never gets a CLAT up.  Everything clatd creates is listed
# here, and every removal is best-effort.
set -u

TABLE=49607

# Policy rule and the table it points at.
while ip -6 rule del table "$TABLE" 2>/dev/null; do :; done
while ip -6 rule del lookup "$TABLE" 2>/dev/null; do :; done
ip -6 route flush table "$TABLE" 2>/dev/null || true

# nftables table.
nft delete table ip6 clatd 2>/dev/null || true

# IPv4 default route through the CLAT, and the persistent TUN device itself
# (tayga --mktun creates it with IFF_PERSIST, so it outlives every process).
ip -4 route del default dev clat metric 2048 2>/dev/null || true
ip -4 route del default dev clat 2>/dev/null || true
ip link del clat 2>/dev/null || true

# State created by clat-setup.py: the NAT64 prefix route and the CLAT's own IPv6
# address on the modem interface.
ip -6 route del 64:ff9b::/96 dev wwan0 2>/dev/null || true
if [ -s /run/clat-v6-addr ]; then
    ip -6 address del "$(cat /run/clat-v6-addr)/64" dev wwan0 2>/dev/null || true
    rm -f /run/clat-v6-addr
fi

exit 0
