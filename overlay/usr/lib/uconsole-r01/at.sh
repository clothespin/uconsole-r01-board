#!/bin/bash
# Send one AT command to the modem and print the reply.
#
#   at.sh "AT+CGPS?" 3
#
# The AT port is /dev/sim7600/at, named by udev from the USB product id and
# interface number (70-uconsole-4g.rules); it exists only while the module is
# enumerated, so wait briefly for it rather than fail during a re-enumeration.
set -u
CMD=${1:?usage: at.sh <command> [seconds]}
WAIT=${2:-4}
# One AT client at a time.  Without this, a concurrent probe (the GPS enable
# script, a diagnosis elsewhere) leaves its exchange half-read in the port and
# the next command's output carries the previous command's answer.
mkdir -p /run/lock
exec 9>/run/lock/uconsole-4g-at.lock
flock -w 10 9 || { echo "at.sh: AT port busy"; exit 1; }
PORT=/dev/sim7600/at
for attempt in 1 2 3 4 5; do
    [ -c "$PORT" ] && break
    [ "$attempt" = 5 ] || sleep 2
done
[ -c "$PORT" ] || { echo "at.sh: no $PORT (module off, or not in the 1e0e:9011 personality?)"; exit 1; }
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
