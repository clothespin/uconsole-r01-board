#!/bin/sh
# Re-initialise the SDIO Wi-Fi controller across suspend/resume.
#
# Measured 2026-11-22 14:23-14:40:
#   * s2idle suspend works - `suspend_stats/success` increments and the SoC resumes
#     (the LCD console keeps running), but brcmfmac then reports SDIO data errors,
#     wlan0 disappears, and the board answers neither IPv4 nor IPv6.
#   * Re-binding the SDIO *functions* (`/sys/bus/sdio/drivers/brcmfmac/{un,}bind`)
#     fails with ETIMEDOUT: the card is dead at bus level, not at driver level.
#   * Re-initialising the *controller* works: unbind/bind the sunxi-mmc platform
#     device, and wlan0 is back within ~2 s (verified at 14:39 without suspending).
#
# There is no module tree on this image (`/lib/modules/7.3.5` does not exist,
# CONFIG_BRCMFMAC=y), so a controller reset is the only lever.
#
# systemd-sleep calls this with $1 = pre|post and $2 = the sleep state.  Note that
# suspends must go through `systemctl suspend`/logind for these hooks to run at all;
# `rtcwake -m mem` writes /sys/power/state directly and skips them.
set -u
LOG=/var/log/wifi-resume.log

[ "${1:-}" = post ] || exit 0
case "${2:-}" in
    suspend|mem|freeze|disk) ;;
    *) exit 0 ;;
esac

log() { echo "$(date -Is) $*" >> "$LOG"; }

log "=== post-${2}: wlan0 before: $(ip -brief addr show dev wlan0 2>&1 | tr '\n' ' ')"

# Which host holds the Wi-Fi card?  It is the mmc host with an SDIO (not block) card.
HOST=
for h in /sys/class/mmc_host/mmc*; do
    [ -e "$h" ] || continue
    p=$(readlink -f "$h")
    name=$(basename "${p%/mmc_host/*}")
    ls "$p"/mmc*:*/block >/dev/null 2>&1 && continue   # has a block device: the root card
    ls "$p"/mmc*:* >/dev/null 2>&1 || continue
    HOST=$name
    break
done

if [ -n "${HOST:-}" ]; then
    log "reset controller $HOST"
    echo "$HOST" > /sys/bus/platform/drivers/sunxi-mmc/unbind 2>>"$LOG"
    sleep 2
    echo "$HOST" > /sys/bus/platform/drivers/sunxi-mmc/bind 2>>"$LOG"
else
    log "no SDIO mmc host found - leaving the controller alone"
fi

for i in $(seq 1 20); do
    [ -e /sys/class/net/wlan0 ] && break
    sleep 1
done

systemctl try-restart iwd.service 2>>"$LOG"
sleep 5
systemctl try-restart uconsole-wifi-power.service 2>>"$LOG"

# The link comes back with a link-local address first; DHCP has to be asked again or
# the box sits there with IPv6 only (seen 14:47: the resume hook had restored wlan0
# but the IPv4 lease had not been re-acquired when the guard checked).
command -v networkctl >/dev/null && networkctl reconfigure wlan0 >>"$LOG" 2>&1
for i in $(seq 1 30); do
    ip -4 -brief addr show dev wlan0 2>/dev/null | grep -q '192\.168\.' && break
    sleep 1
done
log "ipv4 after reconfigure: $(ip -4 -brief addr show dev wlan0 2>&1 | tr '\n' ' ')"

if [ -e /sys/class/net/wlan0 ]; then
    log "wlan0 after: $(ip -brief addr show dev wlan0 2>&1 | tr '\n' ' ')"
else
    log "wlan0 MISSING after controller reset - dmesg tail:"
    dmesg | tail -15 >> "$LOG" 2>&1
fi
exit 0
