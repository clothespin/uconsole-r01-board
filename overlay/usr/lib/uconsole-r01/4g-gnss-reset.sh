#!/bin/bash
# Put the SIM7600's GNSS into its simplest, most sensitive configuration and
# then measure it.  Written after the hardware guide and AT manual were read:
#
#   AT+CGNSSMODE=<gnss_mode>,<dpo_mode>    bit0 GLONASS, bit1 BEIDOU,
#   bit2 GALILEO, bit3 QZSS; GPS always on; DPO = dynamic power optimisation.
#   "Module should reboot to take effect."
#   AT+CGPSPMD=<mode>                      bit0 standalone; "Need to restart
#   the module after setting the mode."
#
# Rationale: the receiver is currently asked to search GPS + GLONASS + BEIDOU
# while fed by a 5 mm improvised antenna, with DPO duty-cycling the correlator.
# Narrowing to GPS-only, DPO off, standalone-only maximises dwell time per band
# on a marginal antenna - the configuration most likely to receive at all.
#
#   /usr/lib/uconsole-r01/4g-gnss-reset.sh [--sample 120] [--keep-config]
set -u
SAMPLE=120
KEEP=0
while [ $# -gt 0 ]; do
    case "$1" in
        --sample) SAMPLE=$2; shift 2 ;;
        --keep-config) KEEP=1; shift ;;
        *) shift ;;
    esac
done

log() { echo "$(date +%H:%M:%S) $*"; }
AT() { /usr/lib/uconsole-r01/at.sh "$@"; }

[ -c /dev/gpiochip0 ] || { log "no gpiochip0"; exit 1; }

log "stopping consumers"
systemctl stop gnss-sky gnss-watch uconsole-4g-gps gpsd uconsole-4g-data 2>/dev/null

if [ "$KEEP" = 0 ]; then
    log "GPS-only, DPO off: $(AT AT+CGNSSMODE=0,0 4)"
    log "standalone only:  $(AT AT+CGPSPMD=1 4)"
    log "readback: $(AT AT+CGNSSMODE? 3) / $(AT '+CGPSPMD?' 3)"
fi

log "power off via AT+CPOF"
AT AT+CPOF 5 >/dev/null
for i in $(seq 1 30); do lsusb | grep -qiE '1e0e:9[0-9]{3}' || { log "module off after ${i}s"; break; }; sleep 1; done
lsusb | grep -qiE '1e0e:9[0-9]{3}' && log "WARNING: still on USB"

# The guide's PWRKEY pulse (3.2.1): 100-500 ms active low, typ 500 ms.
# PE13 high through Q1 pulls PWRKEY low, so this is gpioset -t 500ms,0.
log "PWRKEY pulse 500 ms"
gpioset -c gpiochip0 -C 4g-cycle -t 500ms,0 141=1 2>&1 || log "pulse failed"

for i in $(seq 1 40); do lsusb | grep -qiE '1e0e:9[0-9]{3}' && { log "module back after ${i}s"; break; }; sleep 1; done

log "starting data + gps units"
systemctl start uconsole-4g-power 2>/dev/null
systemctl restart uconsole-4g-data 2>/dev/null
sleep 4
systemctl restart uconsole-4g-gps 2>/dev/null
sleep 4
log "CGPS?: $(AT 'AT+CGPS?' 3)"
log "start: $(AT AT+CGPS=1 6)"
log "infocfg: $(AT AT+CGPSINFOCFG=1,255 3)"

log "sampling ${SAMPLE}s"
PORT=$(python3 /usr/lib/uconsole-r01/portfind.py --nmea) || { log "no nmea port"; exit 1; }
python3 /usr/lib/uconsole-r01/gnss-sample.py "$PORT" "$SAMPLE"
log "done"
