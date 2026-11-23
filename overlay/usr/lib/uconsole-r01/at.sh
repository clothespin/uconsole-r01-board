#!/bin/bash
# Send one AT command to the modem and print the reply.
#
#   at.sh "AT+CGPS?" 3
#
# The AT tty is resolved at call time (interface numbers move across
# re-enumerations, so /dev/ttyUSB* names and udev symlinks go stale).
set -u
CMD=${1:?usage: at.sh <command> [seconds]}
WAIT=${2:-4}
# One AT client at a time.  Without this, a concurrent probe (the GPS enable
# script, a diagnosis elsewhere) leaves its exchange half-read in the port and
# the next command's output carries the previous command's answer.
mkdir -p /run/lock
exec 9>/run/lock/uconsole-4g-at.lock
flock -w 10 9 || { echo "at.sh: AT port busy"; exit 1; }
PORT=
for attempt in 1 2 3 4 5; do
    PORT=$(/usr/bin/python3 /usr/lib/uconsole-r01/portfind.py --at 2>/dev/null) && break
    PORT=
    [ "$attempt" = 5 ] || sleep 2
done
[ -n "$PORT" ] || { echo "at.sh: no AT port"; exit 1; }
exec /usr/bin/python3 - "$PORT" "$CMD" "$WAIT" <<'PY2'
import os
import select
import sys
import termios
import time
import tty

port, cmd, wait = sys.argv[1], sys.argv[2], float(sys.argv[3])
fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
tty.setraw(fd)
a = termios.tcgetattr(fd)
a[2] = (a[2] & ~termios.CSIZE) | termios.CS8 | termios.CLOCAL | termios.CREAD
a[4] = a[5] = termios.B115200
termios.tcsetattr(fd, termios.TCSANOW, a)
# Throw away anything another client left buffered: gpsd's probe or the enable
# script can leave a half-finished exchange in the port, and without this the
# next command's output carries the previous command's answer.
drain_end, quiet_since = time.time() + 1.0, time.time()
while time.time() < drain_end:
    r, _, _ = select.select([fd], [], [], 0.1)
    if r:
        try:
            if not os.read(fd, 4096):
                break
        except OSError:
            break
        quiet_since = time.time()
    elif time.time() - quiet_since > 0.3:
        break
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
         if l.strip() and not l.startswith("$") and l.strip() != cmd]
print(" | ".join(lines) if lines else "(no reply)")
PY2
