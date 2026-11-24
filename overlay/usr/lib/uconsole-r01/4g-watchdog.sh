#!/bin/sh
# Keep the cellular link alive: redial when the QMI session or the CLAT goes away.
#
# Run by uconsole-4g-watchdog.timer every minute.  Each branch logs why it acted,
# so `journalctl -t 4g-watchdog` is a record of every recovery it performed.
#
#   no modem on USB        -> power-cycle the module (PWRKEY/RESET) and redial
#   packet service down    -> radio off? then redial
#   no IPv6 on wwan0       -> redial (the PDP context died)
#   no IPv6 default route  -> redial
#   no IPv6 reachability   -> radio off? redial (a stale QMI session still says
#                             'connected' but carries nothing)
#   clatd not running      -> restart just clatd
#   clat dev missing       -> restart just clatd
#
# A restart is skipped if the previous one was less than MIN_INTERVAL ago, so a
# genuinely broken network cannot turn into a restart loop every minute.
set -u

MIN_INTERVAL=180
STAMP=/run/uconsole-4g-watchdog.last
DEV=/dev/uconsole-qmi          # udev: 70-uconsole-4g.rules (the cdc-wdm index moves)
USBPID=$(lsusb 2>/dev/null | awk '{for (i=1;i<=NF;i++) if ($i ~ /^1e0e:/) {print $i; exit}}')
PROBE=2001:4860:4860::8888      # Google DNS64: reachable only with a live PDP
AT_PORT=$(/usr/bin/python3 /usr/lib/uconsole-r01/portfind.py --at 2>/dev/null)
[ -n "$AT_PORT" ] || AT_PORT=/dev/ttyUSB-at   # udev name, may be stale

log() { logger -t 4g-watchdog -- "$*"; }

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

redial() {
	if recent; then
		log "skip redial: last action $(( $(date +%s) - $(cat "$STAMP") ))s ago ($*)"
		return 0
	fi
	stamp
	log "redialling: $*"
	systemctl restart uconsole-4g-data.service
	sleep 15
	return 0
}

if ! lsusb | grep -q 1e0e:9001; then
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
# it is off nothing below can work, so fix that first.
if [ "$(radio_state)" = "0" ]; then
	radio_on
fi

# A dial in progress must not be trampled by another restart.
case "$(systemctl is-active uconsole-4g-data 2>/dev/null)" in
activating)
	log "data service is still activating - leaving it alone"
	exit 0
	;;
esac

if [ -c "$DEV" ]; then
	status=$(timeout 20 qmicli -d "$DEV" -p --wds-get-packet-service-status 2>&1 || true)
	case "$status" in
	*"Connection status: 'connected'"*) ;;
	*)
		redial "packet service: $(echo "$status" | tr '\n' ' ' | cut -c1-120)"
		;;
	esac
else
	redial "no $DEV"
fi

# RNDIS firmware: IPv4 over usb0 from the module's own NAT, no wwan0 to test.
if [ "$USBPID" = "1e0e:9011" ]; then
	if [ -z "$(ip -4 -brief addr show dev usb0 scope global 2>/dev/null)" ]; then
		redial "no IPv4 address on usb0"
	fi
	if ! ping -4 -c1 -W3 -I usb0 8.8.8.8 2>&1 | grep -q " 0% packet loss"; then
		redial "no IPv4 reachability via usb0"
	fi
	exit 0
fi

if [ -z "$(ip -6 -brief addr show dev wwan0 scope global 2>/dev/null)" ]; then
	redial "no global IPv6 address on wwan0"
fi

if ! ip -6 route show default dev wwan0 2>/dev/null | grep -q default; then
	redial "no IPv6 default route via wwan0"
fi

# Liveness: a QMI session can claim 'connected' while the radio is off
# (AT+CFUN=0) and nothing is carried.  One ICMPv6 packet a minute costs nothing.
if ! ping -6 -c1 -W3 -I wwan0 "$PROBE" 2>&1 | grep -q " 0% packet loss"; then
	redial "no IPv6 reachability via wwan0"
fi

if ! systemctl is-active --quiet clatd; then
	if recent; then
		log "skip clatd restart: last action <${MIN_INTERVAL}s ago"
	else
		stamp
		log "clatd not running - restarting it"
		systemctl restart clatd.service
	fi
elif [ ! -e /sys/class/net/clat ]; then
	if recent; then
		log "skip clatd restart: last action <${MIN_INTERVAL}s ago"
	else
		stamp
		log "clat device missing - restarting clatd"
		systemctl restart clatd.service
	fi
fi
