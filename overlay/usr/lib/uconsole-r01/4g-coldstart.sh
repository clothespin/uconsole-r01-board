#!/bin/bash
# A *true* module cold start: release PWRKEY, power down with AT+CPOF, power back
# up with a PWRKEY pulse.
#
# Why the existing cycle is not enough: uconsole-4g-power drives POWER_MCU
# (PE13, line 141) high and keeps it there, which holds the module's PWRKEY low
# permanently - the hardware guide's "automatic power on by connecting PWRKEY to
# ground" configuration.  In that state AT+CPOF powers the module down and it
# immediately restarts by itself (observed: off after 5 s, back after 6-7 s), so
# the GNSS receiver never loses power.  Only with the line released does the
# module stay off (verified 2026-11-22 01:05), which is the state the guide's
# sequence assumes.
#
#   /usr/lib/uconsole-r01/4g-coldstart.sh [--sample 90]
set -u
SAMPLE=90
[ "${1:-}" = "--sample" ] && SAMPLE=$2

log() { echo "$(date +%H:%M:%S) $*"; }
AT() { /usr/lib/uconsole-r01/at.sh "$@"; }
usb() { lsusb 2>/dev/null | grep -ci '1e0e:900'; }

# Consumers are stopped below and must come back even if this script is killed
# or exits early; leaving them down is what happened on 2026-11-22 02:41 when a
# probe was interrupted, and the board sat with no data link, no gpsd and a
# stopped GNSS watcher.
restore_consumers() {
    log "restoring consumers"
    systemctl start uconsole-4g-power 2>/dev/null
    systemctl start uconsole-4g-data 2>/dev/null
    systemctl start uconsole-4g-gps 2>/dev/null
    systemctl start clatd 2>/dev/null
    systemctl start uconsole-link-dns.timer 2>/dev/null
    systemctl start gpsd 2>/dev/null
    systemctl start uconsole-gnss-watch 2>/dev/null
}
trap restore_consumers EXIT INT TERM

log "stopping consumers"
systemctl stop uconsole-gnss-watch uconsole-4g-gps gpsd clatd uconsole-4g-data 2>/dev/null

log "releasing POWER_MCU (line 141)"
systemctl stop uconsole-4g-power 2>/dev/null
systemctl kill -s KILL uconsole-4g-power 2>/dev/null
sleep 2
line=$(gpioinfo -c gpiochip0 141 141 2>/dev/null | tail -1)
log "line141: $line"
case "$line" in
    *consumer=*) log "WARNING: line still claimed, power cycle will not be cold" ;;
esac

log "CPOF: $(AT AT+CPOF 4)"
for i in $(seq 1 30); do [ "$(usb)" = 0 ] && { log "off after ${i}s"; break; }; sleep 1; done
sleep 8
if [ "$(usb)" != 0 ]; then
    log "module restarted by itself - not a cold cycle"
else
    log "stays off (confirmed 8 s)"
fi

log "PWRKEY pulse 500 ms"
gpioset -c gpiochip0 -C 4g-cycle -t 500ms,0 141=1 2>&1 || log "pulse failed"
for i in $(seq 1 40); do [ "$(usb)" = 1 ] && { log "usb back after ${i}s"; break; }; sleep 1; done
sleep 8

log "CGPS?: $(AT 'AT+CGPS?' 3)"
log "CGNSSMODE: $(AT 'AT+CGNSSMODE?' 3)"
log "CGPSPMD: $(AT 'AT+CGPSPMD?' 3)"
log "NMEA cfg: $(AT AT+CGPSINFOCFG=1,255 3)"

PORT=$(python3 /usr/lib/uconsole-r01/portfind.py --nmea) || { log "no nmea port"; exit 1; }
log "sampling ${SAMPLE}s on $PORT"
python3 /usr/lib/uconsole-r01/gnss-sample.py "$PORT" "$SAMPLE"
log "done"
