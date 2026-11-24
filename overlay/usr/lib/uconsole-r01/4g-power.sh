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
# Verified on #85/#86: modem enumerates as 1e0e:9001 about 8-15 s later,
# ttyUSB0-4 bound by the option driver.  Idempotent: re-running only re-pulses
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
    local at port
    for at in /dev/ttyUSB-at /dev/ttyUSB2 /dev/ttyUSB3; do
        [ -c "$at" ] || continue
        port=$at
        break
    done
    if [ -n "${port:-}" ]; then
        log "sending AT+CPWROFF on $port"
        python3 - "$port" <<'PY' || true
import os, select, sys, termios, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
os.write(fd, b"AT+CPWROFF\r")
deadline = time.time() + 8
buf = b""
while time.time() < deadline:
    r, _, _ = select.select([fd], [], [], 0.3)
    if r:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
        if b"OK" in buf or b"ERROR" in buf:
            print(buf.decode(errors="replace").strip())
            break
os.close(fd)
PY
    else
        log "no AT port: module not up, nothing to power down"
    fi

    # This firmware answers ERROR to AT+CPWROFF (measured 2026-11-22 14:05), so the
    # fallback is the power key: 4500 ms presses PWRKEY long enough to shut down
    # (polarity table in the header; the module leaves USB 19-24 s later).
    for attempt in 1 2; do
        for i in $(seq 1 12); do
            if ! lsusb -d 1e0e: >/dev/null 2>&1; then
                log "module powered down (gone from USB after ${i}s); letting the shutdown finish"
                date +%s > /run/uconsole-4g/powered-off-at 2>/dev/null || true
                sleep 10
                exit 0
            fi
            sleep 1
        done
        [ "$attempt" = 1 ] || break
        log "still on USB after AT+CPWROFF - pressing PWRKEY 4500 ms"
        press_key 4500
    done
    # 12 s is enough in every measurement so far (1 s and 8 s), and this runs from
    # ExecStop, i.e. on `systemctl stop` and on shutdown.  A shutdown does not need
    # the press at all - the rails drop and the module goes with them - so the wait
    # is short and never fatal; a mid-session stop is what this is really for.
    for i in $(seq 1 12); do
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
# not others (2026-11-22 06:54 boot: two attempts needed), so press for 2600 ms
# (manual 3.2.1 asks for 2.5 s) and retry once if it does not enumerate.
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
press_key 3000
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
    log "not enumerated after ${ENUM_WAIT} s - pressing again"
    press_key 3000
    sleep 3
done
fail "modem did not enumerate within $((ENUM_WAIT * 2)) s"
