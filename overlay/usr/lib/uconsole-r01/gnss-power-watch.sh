#!/bin/sh
# Wait for external power to be removed, then measure the GNSS power step.
#
#   systemd-run --unit=gnss-power-watch --collect /usr/lib/uconsole-r01/gnss-power-watch.sh [hours]
#
# Runs on the device so an SSH drop cannot stop it.  It exits after the test, or
# after the timeout, whichever comes first.
set -u
HOURS=${1:-12}
DEADLINE=$(( $(date +%s) + HOURS * 3600 ))
AC=/sys/class/power_supply/axp22x-ac/online

echo "watching $AC for up to ${HOURS}h from $(date -Is)"
while :; do
    now=$(date +%s)
    [ "$now" -ge "$DEADLINE" ] && { echo "timeout, never unplugged"; exit 0; }
    if [ "$(cat "$AC" 2>/dev/null || echo 1)" = "0" ]; then
        echo "unplugged at $(date -Is), measuring"
        sleep 5
        /usr/lib/uconsole-r01/gnss-power-signature.sh 45
        exit $?
    fi
    sleep 15
done
