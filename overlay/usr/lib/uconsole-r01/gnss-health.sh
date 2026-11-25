#!/bin/bash
# GNSS health observer: records how long the receiver has been silent, and does
# nothing else.
#
# History: this started as a watchdog that PWRKEY-cycled the modem when the
# engine said "+CGPS: 1,1" but no satellites had appeared for an hour.  That was
# wrong, and measurably harmful: a module power cycle resets the GNSS engine, so
# every cycle threw away the acquisition in progress.  On 2026-11-24 06:47 the
# cycle fired 11 s into a fresh boot and restarted the receiver underneath a live
# trace (journal: "gnss-health: restarted uconsole-4g-data").  Silence is the
# *expected* state until a cold fix, which can take minutes; cycling cannot
# create satellites, only postpone them.
#
# The wedged-engine case that motivated the original watchdog is now avoided at
# the source: 4g-gps-enable leaves a running engine alone instead of issuing
# CGPS=0/CGPS=1, which is what used to kill reception.
#
#   gnss-health.sh            # run one check (systemd timer calls this)
set -u

STATE=/run/uconsole-4g/gnss-state
STAMP=/run/uconsole-4g/gnss-last-cycle
AT=/usr/lib/uconsole-r01/at.sh
SOAK_CSV=/var/log/gnss-soak.csv
COOLDOWN=${GNSS_HEALTH_COOLDOWN:-7200}
SILENT_SECONDS=${GNSS_HEALTH_SILENT:-1800}   # 30 minutes of silence before acting

now=$(date +%s)

log() { echo "gnss-health: $*"; }

# Engine must claim to be running; a stopped engine is uconsole-4g-gps's business.
engine=$("$AT" 'AT+CGPS?' 4 2>/dev/null | tr -d '\r' | grep -o '+CGPS: [0-9],[0-9]' | head -1)
case "${engine:-}" in
    *': 1,'*) ;;
    *) log "engine not on (${engine:-no reply}); nothing to do"; exit 0 ;;
esac

# How long since anything was heard?  Prefer the soak log (it survives reboots
# better than /run), fall back to the live state file.
since=""
if [ -r "$SOAK_CSV" ]; then
    since=$(awk -F, 'NR>1 && $5+0 > 0 {t=$1} END {if (t) print t}' "$SOAK_CSV")
fi
if [ -z "$since" ] && [ -r "$STATE" ]; then
    since=$(awk -F, '/since=/ {sub("since=", "", $1); print $1}' "$STATE" 2>/dev/null)
fi

if [ -z "${since:-}" ]; then
    # Nothing has ever been heard: measure silence from boot, so a fresh board
    # gets the same grace period rather than an immediate cycle.
    since=$(date -d "$(uptime -s)" +%s)
fi

silent=$((now - since))
if [ "$silent" -lt "$SILENT_SECONDS" ]; then
    log "heard ${silent}s ago (< ${SILENT_SECONDS}s); no action"
    exit 0
fi

if [ -r "$STAMP" ]; then
    last=$(cat "$STAMP" 2>/dev/null || echo 0)
    if [ $((now - last)) -lt "$COOLDOWN" ]; then
        log "silent ${silent}s but cycled $((now - last))s ago (< ${COOLDOWN}s); holding"
        exit 0
    fi
fi

log "silent ${silent}s with ${engine} - observer only, no action"
# Deliberately no power cycle here: see the header.  A cycle resets the very
# acquisition this watchdog would be trying to protect.
exit 0
