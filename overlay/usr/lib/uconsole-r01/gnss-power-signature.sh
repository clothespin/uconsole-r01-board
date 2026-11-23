#!/bin/sh
# Measure the battery-current step when the GNSS engine starts.
#
#   run on the device, on battery only (axp22x-ac online must be 0):
#     /usr/lib/uconsole-r01/gnss-power-signature.sh [seconds-per-phase]
#
# The SIM7600 hardware guide lists ~100 mA for the GNSS mode (p42/43).  If the
# engine claims to be on but the current does not step by that order of
# magnitude, the receiver's RF section is not being powered - which is a
# different fault from a poor antenna, and the only measurement that separates
# them without opening anything.
set -u
A=/usr/lib/uconsole-r01/at.sh
BAT=/sys/class/power_supply/axp20x-battery
SECS=${1:-45}

ac=$(cat /sys/class/power_supply/axp22x-ac/online 2>/dev/null || echo "?")
echo "battery: $(cat $BAT/status) $(cat $BAT/capacity)% | ac_online=$ac"
if [ "$ac" != "0" ]; then
    echo "REFUSING: external power is connected ($ac). Unplug and rerun."
    echo "          (with input power the battery only reports charge current)"
    exit 2
fi

avg() {
    n=$1
    s=0
    i=0
    while [ "$i" -lt "$n" ]; do
        s=$((s + $(cat $BAT/current_now)))
        i=$((i + 1))
        sleep 1
    done
    echo $((s / n))
}

systemctl stop uconsole-gnss-watch 2>/dev/null || true
trap 'systemctl start uconsole-gnss-watch 2>/dev/null || true' EXIT INT TERM

echo "--- engine OFF (cold start, then leave it stopped) ---"
/usr/lib/uconsole-r01/4g-coldstart.sh >/tmp/powersig-cold.log 2>&1
sleep 5
state=$("$A" "AT+CGPS?" 4 | tr -d '\r' | tr '\n' ' ')
echo "state: $state"
off=$(avg "$SECS")
echo "engine_off_uA=$off"

echo "--- engine ON ---"
"$A" "AT+CGPS=1" 8 >/dev/null
sleep 20
state=$("$A" "AT+CGPS?" 4 | tr -d '\r' | tr '\n' ' ')
echo "state: $state"
on=$(avg "$SECS")
echo "engine_on_uA=$on"

echo "delta_mA=$(( (on - off) / 1000 ))"
echo "expect ~+100 mA if the GNSS receiver is actually powered (hardware guide p42)"
