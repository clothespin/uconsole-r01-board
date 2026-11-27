#!/bin/sh
# Keep the RNDIS data link alive: restart the data unit when usb0 stops working.
#
# Run by uconsole-4g-watchdog.timer every minute.  Each branch logs why it acted,
# so `journalctl -t 4g-watchdog` is a record of every recovery it performed.
#
#   no modem on USB            -> cycle the module (PWRKEY/RESET) and re-run data
#   radio left off (CFUN=0)    -> turn it back on (AT, under the AT lock)
#   usb0 absent / no IPv4 lease-> restart the data unit
#   no IPv4 default route      -> restart the data unit
#   no IPv4 reachability       -> restart the data unit
#
# The link is RNDIS only (module personality 1e0e:9011): the module runs its own
# PDP, NAT and dual-stack DHCP/RA, so there is no QMI session, no wwan0 and no
# CLAT to babysit.  What is left to check is the Linux side of usb0.
#
# A restart is skipped if the previous one was less than MIN_INTERVAL ago, so a
# genuinely broken network cannot turn into a restart loop every minute.
set -u

MIN_INTERVAL=180
STAMP=/run/uconsole-4g-watchdog.last
STATUS=/run/uconsole-4g/status
DEV=usb0
PROBE=8.8.8.8                  # only used when the module's gateway is unknown
AT_PORT=/dev/sim7600/at        # udev name (70-uconsole-4g.rules)

log() { logger -t 4g-watchdog -- "$*"; }

# The module's own gateway for this link; empty if no status file or no route.
gateway() {
	[ -r "$STATUS" ] || return 0
	sed -n 's/^gateway=//p' "$STATUS" | grep -vx none | head -1
}

recent() {
	[ -f "$STAMP" ] || return 1
	last=$(cat "$STAMP" 2>/dev/null || echo 0)
	now=$(date +%s)
	[ $((now - last)) -lt "$MIN_INTERVAL" ]
}

stamp() { date +%s > "$STAMP"; }

radio_state() {
	[ -c "$AT_PORT" ] || { echo unknown; return; }
	flock -w 15 /run/lock/uconsole-4g-at.lock python3 - "$AT_PORT" <<'PY' 2>/dev/null || echo unknown
import os, select, sys, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
os.write(fd, b"AT+CFUN?\r")
end, buf = time.time() + 4, b""
while time.time() < end:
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
            break
os.close(fd)
txt = buf.decode(errors="replace")
print(txt.split("+CFUN:")[1].split()[0] if "+CFUN:" in txt else "unknown")
PY
}

radio_on() {
	[ -c "$AT_PORT" ] || return 0
	mkdir -p /run/lock
	log "radio is off (CFUN=$(radio_state)) - setting AT+CFUN=1"
	flock -w 15 /run/lock/uconsole-4g-at.lock python3 - "$AT_PORT" <<'PY' 2>/dev/null || true
import os, select, sys, time, tty
fd = os.open(sys.argv[1], os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
os.write(fd, b"AT+CFUN=1\r")
end = time.time() + 10
while time.time() < end:
    r, _, _ = select.select([fd], [], [], 0.3)
    if not r:
        continue
    try:
        if not os.read(fd, 4096):
            break
    except OSError:
        break
os.close(fd)
PY
	sleep 10
}

restart_data() {
	if recent; then
		log "skip restart: last action $(( $(date +%s) - $(cat "$STAMP") ))s ago ($*)"
		return 0
	fi
	stamp
	log "restarting uconsole-4g-data: $*"
	systemctl restart uconsole-4g-data.service
	sleep 15
	return 0
}

# uconsole-4g-assist takes the module through its QMI personality (1e0e:9001) and back when it
# injects an orbit file: for about a minute the module is off the bus, or on it without usb0,
# by design.  A power cycle or a data restart then would undo it half way.
if [ "$(systemctl is-active uconsole-4g-assist 2>/dev/null)" = activating ]; then
	log "uconsole-4g-assist is switching the module's USB personality - leaving the link alone"
	exit 0
fi

# Outside of that, a module in the QMI personality has no usb0 and never will: an interrupted
# injection, or a module that was never switched.  4g-assist.py --guard switches it to 1e0e:9011.
if lsusb | grep -qi '1e0e:9001'; then
	if recent; then
		exit 0
	fi
	stamp
	log "module is in the QMI personality (1e0e:9001) - switching it to 1e0e:9011"
	/usr/bin/python3 /usr/lib/uconsole-r01/4g-assist.py --guard 2>&1 | logger -t 4g-watchdog
	exit 0
fi

if ! lsusb | grep -qiE '1e0e:9[0-9]{3}'; then
	# Power-up belongs to uconsole-4g-power.  While it is starting the module is absent by
	# design, and a restart then kills the start between key presses: on 2026-11-25 11:07:38
	# this timer fired the moment the target started (OnBootSec had long passed), found no
	# modem, and restarted the power unit 2 s into its start.  A second 4500 ms press on a
	# module that is still booting powers it off again.  Only an *active* power unit with
	# no module behind it is this script's business.
	power=$(systemctl is-active uconsole-4g-power 2>/dev/null)
	if [ "$power" != active ]; then
		log "modem not on USB, uconsole-4g-power is ${power:-unknown} - leaving power to it"
		exit 0
	fi
	# The GNSS unit restarts the module itself (AT+CRESET) when the assistance server
	# address changes, and is "activating" while it does.  A key press on a module that
	# is restarting switches it off.
	if [ "$(systemctl is-active uconsole-4g-gps 2>/dev/null)" = activating ]; then
		log "modem not on USB while uconsole-4g-gps is starting - it restarts the module itself"
		exit 0
	fi
	if recent; then
		exit 0
	fi
	stamp
	log "modem missing from USB - cycling module power"
	systemctl restart uconsole-4g-power.service
	sleep 10
	systemctl restart uconsole-4g-data.service
	exit 0
fi

# The radio can be left off (AT+CFUN=0) by any tool that touched the modem; while
# it is off no lease and no packet can arrive, so fix that first.
if [ "$(radio_state)" = "0" ]; then
	radio_on
fi

# A start in progress must not be trampled by a restart.
case "$(systemctl is-active uconsole-4g-data 2>/dev/null)" in
activating)
	log "data service is still activating - leaving it alone"
	exit 0
	;;
esac

if [ ! -d "/sys/class/net/$DEV" ]; then
	restart_data "no $DEV"
	exit 0
fi

if [ -z "$(ip -4 -brief addr show dev "$DEV" scope global 2>/dev/null)" ]; then
	restart_data "no IPv4 address on $DEV (no DHCP lease from the module)"
	exit 0
fi

if ! ip -4 route show default dev "$DEV" 2>/dev/null | grep -q default; then
	restart_data "no IPv4 default route via $DEV"
	exit 0
fi

# Liveness: the lease can survive a module that has stopped forwarding.  Two
# pings a minute to the module's own gateway cost nothing; 8.8.8.8 is only the
# fallback when the status file cannot name the gateway.
probe=$(gateway)
probe=${probe:-$PROBE}
if ! ping -4 -c2 -W2 -I "$DEV" "$probe" >/dev/null 2>&1; then
	restart_data "no IPv4 reachability via $DEV (ping $probe)"
fi
