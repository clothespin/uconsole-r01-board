#!/bin/sh
# Append one battery sample per invocation; driven by uconsole-battery-log.timer.
#
# Fields: epoch  current_uA  voltage_uV  capacity%  status
# The AXP221's percentage is a rough estimate (see docs/14-battery-runtime.md),
# so the current integral, not capacity%, is what the analysis uses.
BAT=/sys/class/power_supply/axp20x-battery
LOG=/var/log/battery-curve.log
read -r cur < "$BAT/current_now"
read -r vol < "$BAT/voltage_now"
read -r cap < "$BAT/capacity"
read -r st  < "$BAT/status"
printf '%s %s %s %s %s\n' "$(date +%s)" "$cur" "$vol" "$cap" "$st" >> "$LOG"
