#!/bin/sh
# Suspend-to-idle test: does `mem` suspend and, more importantly, resume?
#
#   systemd-run --unit=s2idle-test --collect /bin/sh /usr/lib/uconsole-r01/s2idle-test.sh
#
# Runs detached on purpose: the SSH session that starts it will freeze during
# suspend, and a failed resume leaves the board needing a power cycle.
set -u
LOG=/var/log/s2idle-test.log
: > "$LOG"

{
    echo "=== before $(date -Is)"
    echo "uptime_s=$(cut -d. -f1 /proc/uptime)"
    echo "power_state=$(cat /sys/power/state)"
    echo "mem_sleep=$(cat /sys/power/mem_sleep)"
    echo "battery=$(cat /sys/class/power_supply/axp20x-battery/status) $(cat /sys/class/power_supply/axp20x-battery/current_now)uA"
    # Arm the RTC, then suspend THROUGH SYSTEMD: systemd-sleep hooks only run for
    # suspends initiated by logind/systemctl.  `rtcwake -m mem` writes
    # /sys/power/state itself and bypasses them entirely (measured 2026-11-22 14:31:
    # no post hook ran, so the Wi-Fi reset never happened).
    echo "--- rtcwake -m no -s 60 (arm only)"
    rtcwake -v -m no -s 60 2>&1
    echo "wakealarm=$(cat /sys/class/rtc/rtc0/wakealarm)"
    echo "--- systemctl suspend"
    t0=$(date +%s)
    systemctl suspend 2>&1
    rc=$?
    t1=$(date +%s)
    echo "rtcwake rc=$rc elapsed_s=$((t1 - t0))"
    echo "=== after $(date -Is)"
    echo "uptime_s=$(cut -d. -f1 /proc/uptime)"
    echo "success=$(cat /sys/power/suspend_stats/success 2>/dev/null) fail=$(cat /sys/power/suspend_stats/fail 2>/dev/null)"
    echo "last_failed_dev=$(cat /sys/power/suspend_stats/last_failed_dev 2>/dev/null)"
    echo "--- dmesg tail"
    dmesg | tail -20
} >> "$LOG" 2>&1
