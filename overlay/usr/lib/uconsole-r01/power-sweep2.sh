#!/bin/sh
# Second power sweep: display, CPU load, radios — with the governors that #90 added.
#
#   systemd-run --unit=power-sweep --collect /bin/sh /usr/lib/uconsole-r01/power-sweep2.sh
# Log: /var/log/power-sweep2.log
#
# Everything is restored on exit.  Wi-Fi is dropped in one phase, so an SSH
# session will go away; the script keeps running under systemd.
set -u

LOG=/var/log/power-sweep2.log
BAT=/sys/class/power_supply/axp20x-battery
BL=/sys/class/backlight/backlight
GOV=/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
SAVED_BRIGHT=$(cat "$BL/brightness" 2>/dev/null || echo 3)
SAVED_GOV=$(cat "$GOV" 2>/dev/null || echo schedutil)

log() { echo "$*" | tee -a "$LOG" >&2; }

sample() {
	printf '%s\t%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$(cat $BAT/current_now)" \
		"$(cat $BAT/voltage_now)" "$(cat $BAT/capacity)" \
		"$([ -f $BAT/status ] && cat $BAT/status || echo -)" "$(cat $GOV)" >> "$LOG"
}

phase() {
	log "### phase $1 (${2}s) governor=$(cat $GOV) brightness=$(cat $BL/brightness 2>/dev/null) dpms=$(cat /sys/class/drm/card0-DSI-1/dpms 2>/dev/null)"
	i=0
	while [ "$i" -lt "$2" ]; do
		sample "$1" "$i"
		i=$((i + 1))
		sleep 1
	done
}

screen_on() {
	echo on > /sys/class/drm/card0-DSI-1/dpms 2>/dev/null
	echo "$1" > "$BL/brightness" 2>/dev/null
}

load() { # load <freq|-> ; '-' means: leave the governor alone
	for p in /sys/devices/system/cpu/cpu0/cpufreq/*; do :; done
	if [ "$1" = "-" ]; then
		echo performance > "$GOV"
	else
		echo userspace > "$GOV"
		echo "$1" > /sys/devices/system/cpu/cpu0/cpufreq/scaling_setspeed 2>/dev/null || \
			echo "$1" > /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq
	fi
}

restore() {
	log "!!! restore: governor=$SAVED_GOV brightness=$SAVED_BRIGHT, wifi up"
	pkill -f "^yes$" 2>/dev/null
	echo "$SAVED_GOV" > "$GOV" 2>/dev/null
	echo "$SAVED_BRIGHT" > "$BL/brightness" 2>/dev/null
	ip link set wlan0 up 2>/dev/null
}
trap restore EXIT INT TERM

log "=== power sweep 2 $(date -Is) boot=$(cat /proc/sys/kernel/random/boot_id) ==="
log "battery: $(cat $BAT/status) $(cat $BAT/voltage_now) uV $(cat $BAT/current_now) uA cap=$(cat $BAT/capacity)%"
log "governors: $(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_available_governors)"

# 1-4: the display, with the CPU idle at schedutil
echo schedutil > "$GOV" 2>/dev/null || echo ondemand > "$GOV"
screen_on 5;  phase screen-bright5 40
screen_on 3;  phase screen-bright3 40
screen_on 1;  phase screen-bright1 40
echo off > /sys/class/drm/card0-DSI-1/dpms 2>/dev/null
phase screen-off 40

# 5-6: one core pegged, at both ends of the frequency range
yes > /dev/null & YESPID=$!
load -;  phase load-1008 40
load 408000; phase load-408 40
kill $YESPID 2>/dev/null

# 7: everything idle again, then the radios
echo schedutil > "$GOV" 2>/dev/null || echo ondemand > "$GOV"
phase idle-schedutil 40
ip link set wlan0 down
phase wifi-off 50

log "=== done $(date -Is) ==="
