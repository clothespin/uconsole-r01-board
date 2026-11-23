#!/usr/bin/env python3
"""ExecStartPre for clatd: give the CLAT a deterministic IPv6 address and make
NAT64 traffic actually leave through the modem.

Two things have to be true before clatd's tayga can work, and clatd does neither
by itself on this host:

1. **The CLAT's IPv6 address must be local.**  tayga sends with that address as
   the source; a raw socket with a non-local source is dropped by the kernel.
   ``clat-v6-addr shared`` cannot be used here either: "shared" takes the source
   address of the route to the NAT64 prefix, and with the LAN up that route goes
   out wlan0, producing a CLAT address inside the LAN prefix (observed: the LAN
   address, not the carrier's).

2. **64:ff9b::/96 must route via the modem.**  The LAN's IPv6 default route has
   a lower metric than the cellular one, so without an explicit prefix route the
   translated packets go to the LAN router, which cannot reach the carrier's
   NAT64 gateway.  A /96 route for the NAT64 prefix through the modem's default
   gateway, with a low metric, pins NAT64 traffic to the cellular link while all
   other IPv6 traffic stays on whatever is primary.

The address is printed to /run/clat-v6-addr, which the unit passes to clatd.
"""
import pathlib
import subprocess
import sys

PLAT = "wwan0"
NAT64 = "64:ff9b::/96"
STATE = pathlib.Path("/run/clat-v6-addr")

# Interface-specific route: NAT64 always belongs to the cellular link.
NAT64_METRIC = "50"


def run(*cmd, check=True):
    return subprocess.run(cmd, check=check, capture_output=True, text=True)


def first_global_v6(dev):
    out = run("ip", "-6", "-brief", "addr", "show", "dev", dev, "scope", "global").stdout.split()
    for tok in out:
        if "/" in tok and ":" in tok:
            return tok.split("/")[0]
    return None


def main():
    base = first_global_v6(PLAT)
    if base is None:
        print(f"clat-setup: no global IPv6 address on {PLAT}", file=sys.stderr)
        return 1

    # A fixed interface identifier rather than EUI-64: qmi_wwan exposes no MAC
    # for wwan0 (/sys/class/net/wwan0/address is empty), and a fixed IID is
    # easier to recognise in a packet trace.  0xc1a7 matches the conntrack mark
    # clatd uses for the same purpose.
    prefix = base.split(":")[:4]
    clat6 = ":".join(prefix) + ":c1a7::1"

    run("ip", "-6", "address", "replace", f"{clat6}/64", "dev", PLAT)

    gw = None
    for line in run("ip", "-6", "route", "show", "default", "dev", PLAT).stdout.splitlines():
        if " via " in line:
            gw = line.split(" via ")[1].split()[0]
            break
    if gw is None:
        print(f"clat-setup: {PLAT} has no IPv6 default gateway yet", file=sys.stderr)
        return 1

    run("ip", "-6", "route", "replace", NAT64, "via", gw, "dev", PLAT, "metric", NAT64_METRIC)

    STATE.write_text(clat6 + "\n")
    print(f"clat-setup: clat6={clat6} nat64-via={gw} ({PLAT})")
    return 0


if __name__ == "__main__":
    sys.exit(main())
