#!/bin/sh
# Measure what the uConsole actually draws, phase by phase, on battery.
#
# Run it from a root session (it survives losing the network):
#   systemd-run --unit=power-sweep --collect /bin/sh /usr/lib/uconsole-r01/power-sweep.sh
# Log: /var/log/power-sweep.log  (append a line per second of each phase)
#
# The point is to attribute the drain: CPU at 1008 MHz with no idle states, the
# LTE module, Wi-Fi, and the backlight are the candidates, and each phase turns
# exactly one of them off (or on) so the deltas are comparable.
set -u

LOG=/var/log/power-sweep.log
BAT=/sys/class/power_supply/axp20x-battery
SAVED_BRIGHT=$(cat /sys/class/backlight/*/brightness 2>/dev/null | head -1)
SAVED_GOV=$(cat /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor)

log() { echo "$*" | tee -a "$LOG" >&2; }

sample() { # sample <phase> <tag>
	printf '%s\t%s\t%s\t%s\t%s\t%s\n' "$1" "$2" "$(cat $BAT/current_now)" \
		"$(cat $BAT/voltage_now)" "$(cat $BAT/capacity)" \
		"$([ -f $BAT/status ] && cat $BAT/status || echo -)" >> "$LOG"
}

phase() { # phase <name> <seconds>
	log "### phase $1 (${2}s)"
	i=0
	while [ "$i" -lt "$2" ]; do
		sample "$1" "$i"
		i=$((i + 1))
		sleep 1
	done
}

restore() {
	log "!!! restoring: backlight=$SAVED_BRIGHT governor=$SAVED_GOV, wifi up, modem powered"
	[ -n "$SAVED_BRIGHT" ] && echo "$SAVED_BRIGHT" > /sys/class/backlight/*/brightness 2>/dev/null
	echo "$SAVED_GOV" > /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor 2>/dev/null
	ip link set wlan0 up 2>/dev/null
	systemctl start uconsole-4g-power.service 2>/dev/null
	sleep 3
	systemctl start uconsole-4g-data.service 2>/dev/null
}
trap restore EXIT INT TERM

log "=== power sweep $(date -Is) boot=$(cat /proc/sys/kernel/random/boot_id) ==="
log "battery: $(cat $BAT/status) $(cat $BAT/voltage_now) uV $(cat $BAT/current_now) uA"

# 1. everything on, governor performance (the shipped state)
phase baseline-on 45

# 2. CPU: same load, lowest frequency (the governor is 'performance' by default)
echo userspace > /sys/devices/system/cpu/cpu0/cpufreq/scaling_governor
echo 408000 > /sys/devices/system/cpu/cpu0/cpufreq/scaling_setspeed 2>/dev/null \
	|| echo 408000 > /sys/devices/system/cpu/cpu0/cpufreq/scaling_max_freq
phase cpu-408mhz 45

# 3. backlight to minimum
for b in /sys/class/backlight/*/brightness; do echo 0 > "$b"; done
phase backlight-min 45
echo "$SAVED_BRIGHT" > /sys/class/backlight/*/brightness 2>/dev/null

# 4. wi-fi off (SSH will drop here; the script keeps running)
ip link set wlan0 down
phase wifi-off 60

# 5. modem powered off (PE13 low) and its services stopped
systemctl stop uconsole-4g-data.service clatd.service uconsole-4g-gps.service 2>/dev/null
gpioset -c gpiochip0 -C 4g-power -z 141=0 2>/dev/null
phase modem-off 60
lsusb 2>/dev/null | grep -c 1e0e | sed "s/^/modem devices after power-off: /" | tee -a "$LOG" >&2

# 6. wi-fi back, everything off: the floor with radios down
ip link set wlan0 up
phase floor-wifi-only 45

log "=== done $(date -Is) ==="
