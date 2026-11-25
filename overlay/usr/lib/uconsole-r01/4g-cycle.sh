#!/bin/bash
# Power-cycle the SIM7600 the way the hardware guide says to (3.2.2 / 3.2.3).
#
#   /usr/lib/uconsole-r01/4g-cycle.sh [--no-gps-first] [--hard]
#
# Why this exists: uconsole-4g-power drives POWER_MCU (PE13, line 141) HIGH and
# *leaves it there*.  Through Q1 that holds the module's PWRKEY low for as long
# as the unit runs - the manual's "automatic power on by connecting PWRKEY to
# ground" configuration.  While PWRKEY is held low the module cannot see a new
# key press, so `systemctl restart uconsole-4g-power` never power-cycles it.
#
# The guide's sequence, implemented here:
#   3.2.2   power off: PWRKEY active-low pulse, typ 2.5 s  (or AT+CPOF)
#           then wait for USB to drop - T_off(usb) 27...28 s (Table 9)
#   3.2.1   power on:  PWRKEY active-low pulse, 100...500 ms, typ 500 ms
#           then wait for USB - T_on(usb) 11...12 s (Table 8)
#   T_off-on min 0, so powering straight back on is legal.
#   3.2.3   RESET is emergency-only ("when AT+CPOF and PWRKEY have lost
#           efficacy"), 100...500 ms, typ 200 ms - tried as a last resort.
set -u

LINE_PWRKEY=141   # PE13 / POWER_MCU
LINE_RESET=41     # PB9  / RESET_MCU
CHIP=gpiochip0
GPS_FIRST=1
HARD=0
for arg in "$@"; do
    case "$arg" in
        --no-gps-first) GPS_FIRST=0 ;;
        --hard) HARD=1 ;;
    esac
done

log() { echo "cycle: $*"; }
usb_up() { lsusb 2>/dev/null | grep -qiE '1e0e:9[0-9]{3}'; }
wait_usb() { # wait_usb <want 1|0> <seconds>
    local want=$1 i
    for i in $(seq 1 "$2"); do
        if [ "$(usb_up && echo 1 || echo 0)" = "$want" ]; then
            log "usb present=$want after ${i}s"
            return 0
        fi
        sleep 1
    done
    log "usb never became present=$want within ${2}s"
    return 1
}

at() { # at <port> <command> [wait]
    python3 - "$1" "$2" "${3:-4}" <<'PY'
import os, select, sys, termios, time, tty
port, cmd, wait = sys.argv[1], sys.argv[2], float(sys.argv[3])
try:
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
except OSError as exc:
    print(f"open failed: {exc}")
    raise SystemExit(1)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
os.write(fd, (cmd + "\r").encode())
buf, end = b"", time.time() + wait
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.2)
    if r:
        try:
            chunk = os.read(fd, 4096)
        except OSError:
            break
        if not chunk:
            break
        buf += chunk
os.close(fd)
lines = [l.strip() for l in buf.decode("ascii", "replace").replace("\x00", "").splitlines()
         if l.strip() and not l.startswith("$")]
print(" | ".join(lines) or "(no reply)")
PY
}

nmea_sats() { # count satellites with a signal in the next N seconds
    python3 - "${1:-25}" <<'PY'
import os, select, sys, time
dev = "/dev/sim7600/nmea"   # udev name (70-uconsole-4g.rules)
secs = float(sys.argv[1])
fd = os.open(dev, os.O_RDONLY | os.O_NOCTTY | os.O_NONBLOCK)
import tty, termios
tty.setraw(fd)
a = termios.tcgetattr(fd); a[4] = a[5] = 115200
termios.tcsetattr(fd, termios.TCSANOW, a)
buf, end, sats, best = b"", time.time() + secs, set(), 0.0
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.3)
    if r:
        try: buf += os.read(fd, 8192)
        except OSError: break
    while b"\n" in buf:
        line, buf = buf.split(b"\n", 1)
        s = line.decode("ascii", "replace").replace("\r", "")
        if "GSV" not in s: continue
        p = s.split("*")[0].split(",")
        if len(p) < 4: continue
        for i in range(4, len(p) - 3, 4):
            try: cno = float(p[i + 3])
            except ValueError: continue
            if cno > 0:
                sats.add(p[i - 1]); best = max(best, cno)
os.close(fd)
print(f"visible_with_signal={len(sats)} best_cno={best:.0f} dev={dev}")
PY
}

log "=== before ==="
log "modules: $(lsmod | awk '/^option/{print $1}' | tr '\n' ' ')"
log "usb: $(lsusb | grep -i 1e0e || echo none)"
if [ "$GPS_FIRST" = 1 ]; then
    log "CGPS? -> $(at /dev/sim7600/at 'AT+CGPS?' 3)"
    log "GSV: $(nmea_sats 20)"
    log "CGPS=0 -> $(at /dev/sim7600/at 'AT+CGPS=0' 6)"
    sleep 5
fi

log "=== keeping the modem's consumers out of the way ==="
systemctl stop uconsole-4g-data gpsd 2>/dev/null
systemctl stop uconsole-4g-power 2>/dev/null   # releases PE13
sleep 1

if [ "$HARD" = 1 ]; then
    log "=== emergency RESET pulse (3.2.3), 300 ms ==="
    gpioset -c "$CHIP" -C 4g-cycle -t 0.3s,0 "$LINE_RESET=1" || log "RESET pulse failed"
    wait_usb 0 15 || true
    sleep 2
    log "=== PWRKEY 500 ms to power on ==="
    gpioset -c "$CHIP" -C 4g-cycle -t 0.5s,0 "$LINE_PWRKEY=1" || log "PWRKEY pulse failed"
    wait_usb 1 25
else
    log "=== AT+CPOF (3.2.2 method 2) ==="
    log "CPOF -> $(at /dev/sim7600/at 'AT+CPOF' 5)"
    if ! wait_usb 0 30; then
        log "=== CPOF did not power it down; PWRKEY 2.5 s (3.2.2 method 1) ==="
        gpioset -c "$CHIP" -C 4g-cycle -t 2.5s,0 "$LINE_PWRKEY=1" || log "PWRKEY pulse failed"
        wait_usb 0 30 || log "still on USB"
    fi
    log "=== PWRKEY 500 ms to power on (3.2.1) ==="
    gpioset -c "$CHIP" -C 4g-cycle -t 0.5s,0 "$LINE_PWRKEY=1" || log "PWRKEY pulse failed"
    wait_usb 1 25 || log "did not come back"
fi

log "=== after: restart consumers ==="
systemctl start uconsole-4g-power 2>/dev/null || true
systemctl restart uconsole-4g-data 2>/dev/null || true
systemctl restart gpsd 2>/dev/null || true
sleep 5
log "usb: $(lsusb | grep -i 1e0e || echo none)"
[ -c /dev/sim7600/at ] && {
    log "CGPS? -> $(at /dev/sim7600/at 'AT+CGPS?' 3)"
    # Not AT+CGPS=1 here: an engine started within ~60 s of power-up dies with the
    # module's boot-time NMEA output and stays wedged until the next power cycle
    # (4g-gps-enable.py).  The GNSS unit waits for that event before it starts.
    log "restarting uconsole-4g-gps (waits for the module's boot event)"
    systemctl restart uconsole-4g-gps || log "uconsole-4g-gps failed - see journalctl -u uconsole-4g-gps"
    log "GSV: $(nmea_sats 30)"
}
log "=== done ==="
