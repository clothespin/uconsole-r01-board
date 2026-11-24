#!/bin/bash
# Bring the SIM7600G-H data call up over QMI and hand the result to Linux.
#
#  4g-data.sh start    dial + configure wwan0 (IPv6 PDP; this SIM is IPv6-only)
#  4g-data.sh stop     hang up and remove the interface configuration
#  4g-data.sh status   print the current link state
#
# Why QMI and not PPP: T-Mobile's PDP for this SIM is IPv6-only, so the IPv4
# IPCP negotiated over PPP died the moment the modem tried to route v6 over it.
# The kernel has qmi_wwan, so we skip PPP entirely.
#
# The one non-obvious step is raw-ip: the modem reports link-layer protocol
# raw-ip, while qmi_wwan defaults to 802.3 framing, and with that mismatch
# packets leave the box and nothing ever comes back (rx_packets stays 0).
set -euo pipefail

STATE=/run/uconsole-4g
# DNS64 resolvers that answer over this link.  The carrier advertises
# fd00:976a::9/::10 in the QMI settings, but neither answers from this PDP, and
# without DNS64 an IPv6-only PDP cannot resolve IPv4-only names at all.  Google's
# DNS64 servers do both jobs and are reachable natively (no NAT64 needed).
DNS_SERVERS=${R01_4G_DNS:-"2001:4860:4860::6464 2001:4860:4860::64"}
CID=$STATE/cid
DEV=/dev/uconsole-qmi          # named by udev from the qmi_wwan interface
NET=wwan0

mkdir -p "$STATE"

log() { printf '4g-data: %s\n' "$*"; }

# Which USB personality the module is in decides the whole data path:
#   1e0e:9001  AT/serial (factory)  -> QMI call on wwan0, plus a 464XLAT CLAT for
#                                     IPv4, because the PDP is IPv6-only
#   1e0e:9011  RNDIS (cpi firmware) -> usb0, DHCP from the module, which NATs IPv4
#                                     itself; no QMI, nothing to dial, no CLAT
usb_product() {
    lsusb 2>/dev/null | awk '{for (i = 1; i <= NF; i++) if ($i ~ /^1e0e:/) {print $i; exit}}'
}

start_rndis() {
    local i addr
    for i in $(seq 1 60); do
        [ -d /sys/class/net/usb0 ] && break
        sleep 1
    done
    if [ ! -d /sys/class/net/usb0 ]; then
        log "module is in RNDIS mode but usb0 never appeared"
        return 1
    fi
    ip link set usb0 up || true
    for i in $(seq 1 45); do
        addr=$(ip -4 -brief addr show dev usb0 scope global 2>/dev/null | awk '{print $3; exit}')
        [ -n "$addr" ] && break
        command -v networkctl >/dev/null 2>&1 && networkctl reconfigure usb0 >/dev/null 2>&1 || true
        sleep 2
    done
    if [ -z "${addr:-}" ]; then
        log "usb0 has no IPv4 address after 90 s"
        return 1
    fi
    printf '%s\n' rndis > "$STATE/mode"
    printf '%s\n' "${addr%/*}" > "$STATE/address"
    rm -f "$STATE/stopped"
    log "RNDIS data path up: usb0 ${addr} (module NAT; no QMI, no CLAT)"
    ip -brief addr show dev usb0
}

wait_for_modem() {
    local i
    for i in $(seq 1 60); do
        if [ -e "$DEV" ] && [ -d /sys/class/net/$NET ]; then
            return 0
        fi
        sleep 1
    done
    log "modem did not enumerate within 60 s"
    return 1
}

qmi() { qmicli -p -d "$DEV" "$@"; }

# After a cold boot the module needs 30-60 s to register; dialling before that
# returns QMI CallFailed / 'generic-no-service' and, at boot, turns into a failed
# unit (then a restart 60 s later, which does work -- this just avoids the churn).
wait_for_registration() {
    local i state
    for i in $(seq 1 60); do
        state=$(qmi --nas-get-serving-system 2>/dev/null |
                awk -F': ' '/Registration state/{print $2}' | tr -d "'" | head -1)
        case "$state" in
            registered|roaming) return 0 ;;
        esac
        sleep 2
    done
    log "no network registration after 120 s (state: ${state:-unknown})"
    return 1
}

# "        IPv6 address: 2607:...:1/64" -> 2607:...:1/64
# (qmicli quotes some values -- "CID: '20'" -- and not others, so strip quotes)
field() {
    sed -n "s/^[[:space:]]*$1[[:space:]]*:[[:space:]]*//p" | head -1 | tr -d "'\""
}

dial() {
    wait_for_registration || true
    local out cid attempt
    for attempt in 1 2 3; do
        out=$(qmi --wds-start-network=ip-type=6 --client-no-release-cid)
        cid=$(printf '%s\n' "$out" | field 'CID')
        [ -n "$cid" ] && break
        log "dial attempt $attempt failed: $(printf '%s\n' "$out" | grep -iE 'error|reason' | head -2 | tr '\n' ' ')"
        [ "$attempt" = 3 ] && { log "giving up after 3 attempts"; return 1; }
        sleep 20
    done
    printf '%s\n' "$cid" > "$CID"
    rm -f "$STATE/stopped"
    log "data call up, cid $cid"

    # The module keeps its own clock and this firmware leaves it at 1980-01-05
    # (+CCLK: "80/01/05,..."), 46 years behind.  GNSS assistance, TLS and any
    # timestamped modem log depend on it, so it is set from the system clock once
    # the data call is up - at that point the system clock is NTP-synchronised.
    # CTZU=1 lets the network correct it from NITZ afterwards.
    if [ -x /usr/lib/uconsole-r01/at.sh ]; then
        utc=$(date -u +%y/%m/%d,%H:%M:%S)
        /usr/lib/uconsole-r01/at.sh 'AT+CTZU=1' 4 >/dev/null 2>&1 || true
        /usr/lib/uconsole-r01/at.sh "AT+CCLK=\"${utc}+00\"" 5 >/dev/null 2>&1 || true
        now=$(/usr/lib/uconsole-r01/at.sh 'AT+CCLK?' 4 2>/dev/null | tr -d '\r' | grep -v '^AT' | head -1)
        log "module clock: ${now:-unreadable} (set from $utc UTC)"
    fi
}

read_settings() {
    local cid=$1 attempt
    settings=""
    addr=""
    for attempt in 1 2 3 4 5 6 7 8 9 10; do
        settings=$(qmi --client-cid="$cid" --client-no-release-cid --wds-get-current-settings || true)
        addr=$(printf '%s\n' "$settings" | field 'IPv6 address')
        [ -n "$addr" ] && break
        sleep 2
    done
}

start() {
    # RNDIS firmware states: nothing to dial, the module runs the NAT.
    if [ "$(usb_product)" = "1e0e:9011" ]; then
        start_rndis
        return
    fi
    printf '%s\n' qmi > "$STATE/mode"
    wait_for_modem

    ip link set "$NET" down || true
    echo Y > "/sys/class/net/$NET/qmi/raw_ip"
    # The module also emits router advertisements.  Take the address and gateway
    # from QMI (deterministic) and ignore the RAs, or the kernel adds a second
    # default route at metric 1024 and a SLAAC address that QMI knows nothing
    # about.  Set before the link comes up, so no RA is processed at all.
    echo 0 > "/proc/sys/net/ipv6/conf/$NET/accept_ra" 2>/dev/null || true
    echo 0 > "/proc/sys/net/ipv6/conf/$NET/autoconf" 2>/dev/null || true
    ip link set "$NET" up
    ip link set "$NET" mtu 1500 || true

    if [ -s "$CID" ] && [ ! -e "$STATE/stopped" ]; then
        log "existing call (cid $(cat "$CID")), reconfiguring instead of redialling"
    else
        dial || return 1
    fi

    local cid settings addr gw dns1 dns2
    cid=$(cat "$CID")
    read_settings "$cid"
    if [ -z "${addr:-}" ]; then
        # The cid survives in /run, the call does not: after AT+CFUN=1,1 or a
        # module power cycle the modem comes back with no context and every WDS
        # command on the old cid times out ("Transaction timed out").  The state
        # file is then a lie that keeps the box offline until someone deletes it
        # by hand, so drop it and dial again - once.
        log "cid $cid has no address (stale after a modem reset?); redialling once"
        rm -f "$CID"
        dial || return 1
        cid=$(cat "$CID")
        read_settings "$cid"
    fi
    [ -n "${addr:-}" ] || { log "no IPv6 address in current-settings:"; printf '%s\n' "$settings" | tail -5; return 1; }

    gw=$(printf '%s\n' "$settings" | field 'IPv6 gateway address')
    dns1=$(printf '%s\n' "$settings" | field 'IPv6 primary DNS')
    dns2=$(printf '%s\n' "$settings" | field 'IPv6 secondary DNS')
    addr=${addr%/*}
    gw=${gw:-} ; gw=${gw%/*}

    log "address $addr gateway ${gw:-<none>} dns ${dns1:-} ${dns2:-}"
    printf '%s\n' "$addr" > "$STATE/address"
    printf '%s\n' "${gw:-}" > "$STATE/gateway"

    ip -6 addr flush dev "$NET" || true
    ip -6 addr add "$addr/64" dev "$NET"

    if [ -n "$gw" ]; then
        ip -6 route replace default via "$gw" dev "$NET" metric 700 onlink
    else
        ip -6 route replace default dev "$NET" metric 700
    fi

    # Cellular is the secondary link: give it the higher metric so Wi-Fi stays
    # preferred, and publish the resolvers under this link only.
    if systemctl is-active --quiet systemd-resolved; then
        # shellcheck disable=SC2086
        resolvectl dns "$NET" $DNS_SERVERS || true
        log "resolvers for $NET: $DNS_SERVERS (carrier advertised: ${dns1:-none} ${dns2:-none})"
    fi

    ip -6 -brief addr show dev "$NET"
}

stop() {
    if [ "$(cat "$STATE/mode" 2>/dev/null)" = rndis ]; then
        rm -f "$STATE/address"
        : > "$STATE/stopped"
        log "RNDIS data path stopped (module keeps its own NAT; usb0 left up)"
        return 0
    fi
    local cid=""
    [ -s "$CID" ] && cid=$(cat "$CID")

    if [ -n "$cid" ]; then
        # qmicli blocks for ever if the module was power-cycled underneath it, and
        # a stop that never returns wedges the whole unit (seen 2026-11-22 06:48:
        # stopped-but-deactivating for minutes).  The teardown is best effort anyway:
        # a reboot or a redial renegotiates the call.
        timeout 10 qmi --client-cid="$cid" --client-no-release-cid \
            --wds-stop-network=disable-autoconnect >/dev/null 2>&1 || true
    fi
    rm -f "$CID"
    : > "$STATE/stopped"

    ip -6 addr flush dev "$NET" 2>/dev/null || true
    ip -6 route del default dev "$NET" metric 700 2>/dev/null || true
    systemctl is-active --quiet systemd-resolved && resolvectl revert "$NET" || true

    ip link set "$NET" down 2>/dev/null || true
    log "data call stopped"
}

status() {
    echo "mode:     $(cat "$STATE/mode" 2>/dev/null || echo none)"
    echo "cid:      $(cat "$CID" 2>/dev/null || echo none)"
    echo "address:  $(cat "$STATE/address" 2>/dev/null || echo none)"
    echo "gateway:  $(cat "$STATE/gateway" 2>/dev/null || echo none)"
    ip -6 -brief addr show dev "$NET" 2>/dev/null || echo "$NET: absent"
    ip -6 route show default dev "$NET" 2>/dev/null || true
    qmi --wds-get-packet-service-status 2>/dev/null | tail -2 || true
}

case "${1:-status}" in
    start) start ;;
    stop) stop ;;
    status) status ;;
    *) echo "usage: $0 {start|stop|status}" >&2; exit 2 ;;
esac
