#!/usr/bin/env python3
"""Offline checks of 4g-gps-enable.py against replies captured from the modem (2026-11-26).

No modem and no network: the AT channel, the resolver and the reachability probe are replaced.
Run by tests/run-tests.sh (T8); exits non-zero on the first failed expectation."""
import sys
sys.dont_write_bytecode = True      # never leave a __pycache__ in overlay/: it would ship
import importlib.util
import pathlib

path = pathlib.Path(__file__).resolve().parent.parent / "overlay/usr/lib/uconsole-r01/4g-gps-enable.py"
spec = importlib.util.spec_from_file_location("gps_enable", path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

V6 = "32.1.13.184.0.16.0.32.0.0.0.0.0.0.0.5"
REPLIES = {
    "AT+CGPADDR": f"AT+CGPADDR\r\r\n+CGPADDR: 1,{V6}\r\n+CGPADDR: 2,{V6}\r\n"
                  "+CGPADDR: 3,0.0.0.0,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0\r\n"
                  f"$GPGGA,,,,,,0,,,,,,,,*66\r\n+CGPADDR: 6,192.0.2.118,{V6}\r\n\r\nOK\r\n",
    "AT+CGDCONT?": 'AT+CGDCONT?\r\r\n+CGDCONT: 1,"IP","fast.t-mobile.com","0.0.0.0",0,0,0,0\r\n'
                   '+CGDCONT: 2,"IPV4V6","ims","0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0",0,0,0,0\r\n'
                   '+CGDCONT: 6,"IPV4V6","","0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0",0,0,0,0\r\n\r\nOK\r\n',
    "AT+CSOCKSETPN?": "AT+CSOCKSETPN?\r\r\n+CSOCKSETPN: 1\r\n\r\nOK\r\n",
    "AT+CGPSURL?": 'AT+CGPSURL?\r\r\n+CGPSURL: "172.253.117.192:7276"\r\n\r\nOK\r\n',
    "AT+CGPSSSL?": "AT+CGPSSSL?\r\r\n+CGPSSSL: 0\r\n\r\nOK\r\n",
    "AT+CGPSIPV6?": "AT+CGPSIPV6?\r\r\nERROR\r\n",
}
sent = []
failed = 0


def fake_cmd(fd, text, timeout=1.5):
    sent.append(text)
    return REPLIES.get(text, f"{text}\r\r\nOK\r\n")


def expect(what, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"  not ok: {what}: got {got!r}, want {want!r}")


m.cmd = fake_cmd
m.time.sleep = lambda s: None

expect("NMEA is dropped from a reply", m.lines(REPLIES["AT+CGPADDR"])[-2:],
       [f"+CGPADDR: 6,192.0.2.118,{V6}", "OK"])
expect("contexts with an IPv4 address", m.ipv4_contexts(None), [6])

# profile 1 is IPv6-only on this network: the dual-stack context is selected
sent.clear(); m.choose_socket_profile(None, wait=0)
expect("socket profile moves to the IPv4 context", [c for c in sent if "=" in c], ["AT+CSOCKSETPN=6"])
# ... and is left alone when it already has one
REPLIES["AT+CSOCKSETPN?"] = "AT+CSOCKSETPN?\r\r\n+CSOCKSETPN: 6\r\n\r\nOK\r\n"
sent.clear(); m.choose_socket_profile(None, wait=0)
expect("socket profile with IPv4 is kept", [c for c in sent if "=" in c], [])
# an IMS context is never chosen, even when it is the only one with IPv4
REPLIES["AT+CSOCKSETPN?"] = "AT+CSOCKSETPN?\r\r\n+CSOCKSETPN: 1\r\n\r\nOK\r\n"
keep = REPLIES["AT+CGPADDR"]
REPLIES["AT+CGPADDR"] = f"AT+CGPADDR\r\r\n+CGPADDR: 1,{V6}\r\n+CGPADDR: 2,10.1.2.3,{V6}\r\n\r\nOK\r\n"
sent.clear(); m.choose_socket_profile(None, wait=0)
expect("IMS context is not chosen", [c for c in sent if "=" in c], [])
REPLIES["AT+CGPADDR"] = keep

# server choice: the stored address is kept while it is one of the name's addresses or answers
m.resolve_v4 = lambda host, seconds=8.0: ["142.250.1.192"]
m.answers = lambda addr, seconds=4.0: addr == "172.253.117.192"
expect("stored address that still answers is kept", m.supl_server("172.253.117.192:7276")[0], "172.253.117.192")
m.answers = lambda addr, seconds=4.0: addr == "142.250.1.192"
expect("dead stored address is replaced", m.supl_server("172.253.117.192:7276")[0], "142.250.1.192")
expect("nothing stored: the resolved address", m.supl_server("")[0], "142.250.1.192")
expect("a host name stored by hand is replaced", m.supl_server("supl.google.com:7276")[0], "142.250.1.192")
m.resolve_v4 = lambda host, seconds=8.0: []
m.answers = lambda addr, seconds=4.0: False
expect("no name service: keep what is stored, not settled", m.supl_server("172.253.117.192:7276")[::2],
       ("172.253.117.192", False))
expect("no name service and nothing stored", m.supl_server("")[::2], (None, False))

# configuring: nothing is written when the stored address is good ...
m.resolve_v4 = lambda host, seconds=8.0: ["172.253.117.192"]
sent.clear()
expect("good settings need no restart", m.configure_assistance(None), (False, True))
expect("good settings are not rewritten", [c for c in sent if "=" in c], [])
# ... a new address is written and asks for a restart; apply=False only reports it
m.resolve_v4 = lambda host, seconds=8.0: ["142.250.1.192"]
m.answers = lambda addr, seconds=4.0: addr == "142.250.1.192"
sent.clear()
expect("--restart only reports a server change", m.configure_assistance(None, apply=False), (True, True))
expect("--restart writes nothing", [c for c in sent if "=" in c], [])
sent.clear()
expect("a new server asks for a module restart", m.configure_assistance(None), (True, True))
expect("the new server is written as an address", [c for c in sent if "=" in c], ['AT+CGPSURL="142.250.1.192:7276"'])
# a leftover IPv6 server is cleared
REPLIES["AT+CGPSIPV6?"] = 'AT+CGPSIPV6?\r\r\n+CGPSIPV6: "2001:0db8:0000:0000:0000:0000:0000:00c0",7276\r\n\r\nOK\r\n'
REPLIES["AT+CGPSURL?"] = 'AT+CGPSURL?\r\r\n+CGPSURL: "142.250.1.192:7276"\r\n\r\nOK\r\n'
sent.clear()
expect("an IPv6 server asks for a restart", m.configure_assistance(None), (True, True))
expect("the IPv6 server is cleared", [c for c in sent if "=" in c], ['AT+CGPSIPV6="::",0'])

sys.exit(1 if failed else 0)
