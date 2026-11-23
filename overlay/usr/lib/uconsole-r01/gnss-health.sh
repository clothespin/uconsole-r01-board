#!/bin/bash
# GNSS health watchdog: if the engine says it is running but nothing has been
# heard for a long time, cycle the module's own power (PWRKEY long press).
#
# Why: the receiver has been observed to report "+CGPS: 1,1" while searching
# nothing, and only a PWRKEY cycle resets that (docs/13, traps #101/#118).  The
# watchdog turns that manual recovery into something automatic.
#
#   gnss-health.sh            # run one check (systemd timer calls this)
#
# Rate limited: never cycles more than once per GNSS_HEALTH_COOLDOWN seconds
# (default 7200), because a genuinely blocked sky is not a reason to keep
# power cycling the modem.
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

log "silent ${silent}s with ${engine} - cycling module power (PWRKEY long press)"
date +%s > "$STAMP"
if /usr/bin/r01-4g-power-cycle; then
    log "power cycle completed"
else
    log "power cycle FAILED (exit $?)"
    exit 1
fi

# Bring the engine and its consumers back the way a boot would.
systemctl restart uconsole-4g-data 2>/dev/null || true
log "restarted uconsole-4g-data; next check will judge the result"
