#!/bin/bash
# Power on the uConsole UC-4G extension (SIM7600G-H) on mainline.
#
# Two mainboard nets, named after the R-01 core sheet's GPIO names:
#   POWER_MCU (core GPIO34 = PE13 = gpiochip0 line 141): driving it high makes
#     Q1 (DTC143Z) pull the module's PWRKEY low.  Polarity verified 2026-11-22
#     06:45 (evidence/gps-sky/pwrkey-polarity.txt): 141=1 for 2200 ms powers a
#     stopped module up, 141=1 for 4500 ms powers a running one down, and 141=0
#     does nothing.  The line is a KEY, so it is pressed and released rather than
#     held: a held line leaves the module permanently keyed, and the daemon that
#     used to hold it (gpioset -z) outlived the unit and made the next press fail
#     with EBUSY.
#   RESET_MCU (core GPIO33 = PB9 = gpiochip0 line 41): high for ~5 s, then low.
#
# PB9 is also the base DT's uart0 RX pad (pinmux-pins: "pin 41 (PB9): device
# 2500000.serial function uart0"), and pinctrl refuses to hand a pin to gpio
# while another function owns it, so uart0 is unbound first.  (Preferred fix is
# &uart0 { status = "disabled" } in the DT; see docs/12-4g-modem.md.)
#
# Verified on #85/#86: the modem enumerates about 8-15 s later - as 1e0e:9011, or as 1e0e:9001
# if it was never switched (uconsole-4g-assist then switches it) - with five serial ports bound
# by the option driver.  Idempotent: re-running only re-pulses
# RESET, which the module tolerates.
set -u

log() { echo "4g-power: $*"; }
fail() { log "$*"; exit 1; }

# Powering down: AT+CPWROFF is tried first because it is orderly, but this
# firmware answers ERROR to it (measured 2026-11-22 14:05), so the real mechanism
# is the power key - a 4500 ms press shuts the module down (polarity table above).
# A powered-down module needs a 2600 ms press again, which is what 'on' does.
# Only a real gpioset can hold line 141.  Matching `ps` output for "gpioset" and
# "141" also matches every shell whose command line mentions them - including this
# script's own subshell - and killing those aborted the power cycle mid-way
# (2026-11-22 18:45: the operator's run died this way).  Match the executable.
free_line141() {
    for pid in $(ls /proc | grep -E '^[0-9]+$'); do
        case "$(readlink -f "/proc/$pid/exe" 2>/dev/null)" in
            */gpioset)
                if tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null | grep -q '141'; then
                    log "killing leftover gpioset $pid"
                    kill "$pid" 2>/dev/null
                    sleep 1
                fi
                ;;
        esac
    done
}

# gpioset -t toggles the line after the period but does NOT exit, so a call that waits for
# it to return hangs forever: `systemctl stop uconsole-4g-power` then hit TimeoutStopSec and
# was logged as "Failed with result 'timeout'" (2026-11-23 23:06).  Hold the line for the
# period, then kill the helper so the line is released and the call returns.
hold_line() { # hold_line <line> <consumer> <ms>
    local line=$1 consumer=$2 ms=$3 pid waited=0 limit
    gpioset -c /dev/gpiochip0 -C "$consumer" -t "${ms}ms,0" "$line=1" &
    pid=$!
    limit=$(( ms / 1000 + 2 ))
    while [ "$waited" -lt "$limit" ]; do
        kill -0 "$pid" 2>/dev/null || break
        sleep 1
        waited=$((waited + 1))
    done
    kill "$pid" 2>/dev/null || true
    wait "$pid" 2>/dev/null || true
}

press_key() {
    local ms=$1
    free_line141
    hold_line 141 4g-pwrkey "$ms" || fail "PWRKEY press failed"
    log "PWRKEY pressed ${ms} ms (POWER_MCU)"
}

modem_off() {
    # Press the power key; do NOT send AT+CPWROFF first.
    #
    # Measured 2026-11-24 04:27: the 9011 firmware answers CPWROFF with OK and the
    # module leaves USB, but it comes back in a state that a PWRKEY press does not
    # wake - two 3 s presses and a 5 s press all failed to produce 1e0e on USB, and
    # only a board power cycle (VBAT removal) brought the modem back.  A key press
    # alone has always worked, so the graceful path is gone; set
    # R01_4G_GRACEFUL=1 if a firmware revision ever needs it again.
    if [ "${R01_4G_GRACEFUL:-0}" = 1 ]; then
        port=/dev/sim7600/at
        if [ -c "$port" ]; then
            log "sending AT+CPWROFF on $port (R01_4G_GRACEFUL=1)"
            AT_PORT="$port" /usr/bin/python3 - <<'PYEOF' 2>/dev/null || true
import os, select, termios, time, tty
dev = os.environ["AT_PORT"]
fd = os.open(dev, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
os.write(fd, b"AT+CPWROFF\r")
end = time.time() + 8
while time.time() < end:
    select.select([fd], [], [], 0.3)
os.close(fd)
PYEOF
            sleep 2
        fi
    fi

    # The power key: 4500 ms on a running module is a shutdown (polarity table in
    # the header; it leaves USB within ~25 s).
    press_key 4500
    for i in $(seq 1 30); do
        lsusb -d 1e0e: >/dev/null 2>&1 || { log "module powered down (gone from USB after ${i}s)"; exit 0; }
        sleep 1
    done
    log "module still on USB after the press - leaving it (shutdown drops its rails anyway)"
}

[ -c /dev/gpiochip0 ] || { log "no /dev/gpiochip0 (vendor kernel?) - nothing to do"; exit 0; }

case "${1:-on}" in
    off) modem_off ;;
esac

# Already up?  A previous run (or a previous boot, if the module kept its power)
# leaves the modem powered and the PE13 daemon still holding line 141, so a second
# pulse would fail with EBUSY and drag uconsole-4g-data down with it.  Powering a
# SIM7600 that is already running only risks clipping a live data call.
if lsusb | grep -qiE '1e0e:9[0-9]{3}'; then
    log "modem already powered: $(lsusb | grep -i 1e0e)"
    exit 0
fi

# uart0 owns PB9; release it.  Absent/gone is fine.
u=/sys/bus/platform/drivers/dw-apb-uart/2500000.serial
[ -e "$u" ] && { echo 2500000.serial > /sys/bus/platform/drivers/dw-apb-uart/unbind 2>/dev/null; log "uart0 unbound"; }

# Power key: pressed then released.  2200 ms woke the module on some boots and
# not others (2026-11-22 06:54 boot: two attempts needed), 3000 ms failed twice in
# a row on 2026-11-24 08:00 while a manual 4500 ms press brought it up within 3 s,
# and after a full power cut 3000 ms failed again on 2026-11-25 (08:51:54 press,
# nothing for 60 s; the retry at 08:53:14 enumerated 8 s later).  So press
# 4500 ms: the same duration 'off' uses, which is safe here because this path
# only runs when the module is absent from USB by the check above.  Retry once if
# it does not enumerate.
# EBUSY means something else still holds the line - clear it, because gpioset
# exits non-zero without pressing at all.
# A press that lands while the module is still shutting down is ignored, so wait out
# the tail of a recent power-off before pressing.
if [ -r /run/uconsole-4g/powered-off-at ]; then
    off_at=$(cat /run/uconsole-4g/powered-off-at 2>/dev/null || echo 0)
    age=$(( $(date +%s) - off_at ))
    if [ "$age" -lt 15 ]; then
        log "recent power-off (${age}s ago): waiting $((15 - age))s before pressing"
        sleep $((15 - age))
    fi
fi

# The order matters: press the key first, give the module a moment to wake (RESET
# while it is still off would be ignored), then pulse RESET.
press_key 4500
sleep 2

# PB9: high 5 s, then low (the vendor script's sleep 5; gpioset -t toggles).
hold_line 41 4g-reset 5000 || fail "PB9 pulse failed"
log "PB9 pulsed (RESET_MCU)"

# Wait for enumeration so the unit's result reflects reality.  20 s was too short for a
# cold module: the 2026-11-23 22:50 boot pressed, saw nothing for 20 s, pressed again, and
# the module only appeared at ~50 s - the second press was unnecessary and the unit had
# already reported a state that no longer matched reality.  60 s covers a cold start.
ENUM_WAIT=${ENUM_WAIT:-60}
for attempt in 1 2; do
    for _ in $(seq 1 "$ENUM_WAIT"); do
        if lsusb | grep -qiE '1e0e:9[0-9]{3}'; then
            log "modem present: $(lsusb | grep -i 1e0e)"
            exit 0
        fi
        sleep 1
    done
    [ "$attempt" = 1 ] || break
    log "not enumerated after ${ENUM_WAIT} s - pressing again (4500 ms)"
    press_key 4500
    sleep 3
done
fail "modem did not enumerate within $((ENUM_WAIT * 2)) s"
