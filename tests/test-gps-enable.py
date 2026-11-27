#!/usr/bin/env python3
"""Offline checks of 4g-gps-enable.py against replies in the form the modem gives them.

The replies were captured from the modem on 2026-11-26; the addresses and the carrier's APN in
them are replaced with documentation values (192.0.2.0/24, 198.51.100.0/24, 203.0.113.0/24,
2001:db8::/32, *.example).  No modem and no network: the AT channel, the resolver, the
reachability probe and - for the session-limit checks - the clock are replaced.
Run by tests/run-tests.sh (T8); exits non-zero if an expectation failed."""
import sys
sys.dont_write_bytecode = True      # never leave a __pycache__ in overlay/: it would ship
import importlib.util
import os
import pathlib
import tempfile

path = pathlib.Path(__file__).resolve().parent.parent / "overlay/usr/lib/uconsole-r01/4g-gps-enable.py"
spec = importlib.util.spec_from_file_location("gps_enable", path)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

V6 = "32.1.13.184.0.16.0.32.0.0.0.0.0.0.0.5"        # 2001:db8:10:20::5 as the modem prints it
OLD, NEW = "198.51.100.192", "203.0.113.192"        # a stored SUPL server address and a new one
REPLIES = {
    "AT+CGPADDR": f"AT+CGPADDR\r\r\n+CGPADDR: 1,{V6}\r\n+CGPADDR: 2,{V6}\r\n"
                  "+CGPADDR: 3,0.0.0.0,0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0\r\n"
                  f"$GPGGA,,,,,,0,,,,,,,,*66\r\n+CGPADDR: 6,192.0.2.118,{V6}\r\n\r\nOK\r\n",
    "AT+CGDCONT?": 'AT+CGDCONT?\r\r\n+CGDCONT: 1,"IP","carrier.example","0.0.0.0",0,0,0,0\r\n'
                   '+CGDCONT: 2,"IPV4V6","ims","0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0",0,0,0,0\r\n'
                   '+CGDCONT: 6,"IPV4V6","","0.0.0.0.0.0.0.0.0.0.0.0.0.0.0.0",0,0,0,0\r\n\r\nOK\r\n',
    "AT+CSOCKSETPN?": "AT+CSOCKSETPN?\r\r\n+CSOCKSETPN: 1\r\n\r\nOK\r\n",
    "AT+CGPSURL?": f'AT+CGPSURL?\r\r\n+CGPSURL: "{OLD}:7276"\r\n\r\nOK\r\n',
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
m.resolve_v4 = lambda host, seconds=8.0: [NEW]
m.answers = lambda addr, seconds=4.0: addr == OLD
expect("stored address that still answers is kept", m.supl_server(f"{OLD}:7276")[0], OLD)
m.answers = lambda addr, seconds=4.0: addr == NEW
expect("dead stored address is replaced", m.supl_server(f"{OLD}:7276")[0], NEW)
expect("nothing stored: the resolved address", m.supl_server("")[0], NEW)
expect("a host name stored by hand is replaced", m.supl_server("supl.example:7276")[0], NEW)
m.resolve_v4 = lambda host, seconds=8.0: []
m.answers = lambda addr, seconds=4.0: False
expect("no name service: keep what is stored, not settled", m.supl_server(f"{OLD}:7276")[::2], (OLD, False))
expect("no name service and nothing stored", m.supl_server("")[::2], (None, False))

# configuring: nothing is written when the stored address is good ...
m.resolve_v4 = lambda host, seconds=8.0: [OLD]
sent.clear()
expect("good settings need no restart", m.configure_assistance(None), (False, True))
expect("good settings are not rewritten", [c for c in sent if "=" in c], [])
# ... a new address is written and asks for a restart; apply=False only reports it
m.resolve_v4 = lambda host, seconds=8.0: [NEW]
m.answers = lambda addr, seconds=4.0: addr == NEW
sent.clear()
expect("--restart only reports a server change", m.configure_assistance(None, apply=False), (True, True))
expect("--restart writes nothing", [c for c in sent if "=" in c], [])
sent.clear()
expect("a new server asks for a module restart", m.configure_assistance(None), (True, True))
expect("the new server is written as an address", [c for c in sent if "=" in c], [f'AT+CGPSURL="{NEW}:7276"'])
# a leftover IPv6 server is cleared
REPLIES["AT+CGPSIPV6?"] = 'AT+CGPSIPV6?\r\r\n+CGPSIPV6: "2001:0db8:0000:0000:0000:0000:0000:00c0",7276\r\n\r\nOK\r\n'
REPLIES["AT+CGPSURL?"] = f'AT+CGPSURL?\r\r\n+CGPSURL: "{NEW}:7276"\r\n\r\nOK\r\n'
sent.clear()
expect("an IPv6 server asks for a restart", m.configure_assistance(None), (True, True))
expect("the IPv6 server is cleared", [c for c in sent if "=" in c], ['AT+CGPSIPV6="::",0'])

# --- the modem's 3000 s limit: when it is due, and what a restart near it does -------------------
# Measured 2026-11-26/27 (module docstring): the limit is armed by the first start after a module
# boot or after its own expiry, a later start does not move it, and a restart only outlives it if
# the engine is off when it runs out.
tmp = os.environ.get("UC_R01_TEST_TMP") or tempfile.mkdtemp(prefix="gps-enable-test.")
rec = pathlib.Path(tmp) / "gnss-session"
m.SESSION_RECORD = str(rec)
m.session_id = lambda: "boot/1"
rec.unlink(missing_ok=True)
expect("no record: the limit runs from this start", m.limit_due(1000.0), 4000.0)
rec.write_text("boot/1 1000 1,2 4000\n")
expect("a start while the limit runs does not move it", m.limit_due(2000.0), 4000.0)
expect("a start after the limit ran out arms it again", m.limit_due(4010.0), 7010.0)
rec.write_text("boot/0 1000 1,2 4000\n")
expect("another module session: armed by this start", m.limit_due(2000.0), 5000.0)
rec.write_text("boot/1 1000 1,2\n")
expect("a record without a due time: 3000 s after its start", m.limit_due(2000.0), 4000.0)
rec.write_text("nonsense\n")
expect("an unreadable record: armed by this start", m.limit_due(2000.0), 5000.0)

clock = [0.0]
engine = {"on": True, "stuck": False, "started": []}


def engine_cmd(fd, text, timeout=1.5):
    """The modem's side of a session: AT+CGPS? reports it, =0 stops it unless it is stuck."""
    sent.append(text)
    if text == "AT+CGPS?":
        return "AT+CGPS?\r\r\n+CGPS: %s\r\n\r\nOK\r\n" % ("1,2" if engine["on"] else "0,1")
    if text == "AT+CGPS=0":
        engine["on"] = engine["on"] and engine["stuck"]
        return "AT+CGPS=0\r\r\nOK\r\n"
    if text.startswith("AT+CGPS=1"):
        engine["on"] = True
        engine["started"].append(clock[0])
        return f"{text}\r\r\nOK\r\n"
    return REPLIES.get(text, f"{text}\r\r\nOK\r\n")


def scene(now, record, on=True, stuck=False):
    clock[0] = now
    engine.update(on=on, stuck=stuck, started=[])
    rec.write_text(record)


m.cmd = engine_cmd
m.time.time = lambda: clock[0]
m.time.sleep = lambda s: clock.__setitem__(0, clock[0] + max(0.0, s))
REPLIES["AT+CGPSIPV6?"] = "AT+CGPSIPV6?\r\r\nERROR\r\n"       # settled assistance: nothing to change
m.resolve_v4 = lambda host, seconds=8.0: [NEW]
m.answers = lambda addr, seconds=4.0: True

scene(2000.0, "boot/1 1000 1,2 4000\n")
expect("restart far from the limit", m.restart_session(None), 0)
expect("... starts after the usual gap", engine["started"], [2000.0 + m.STOP_START_GAP])
expect("... and the due time stands", rec.read_text().split(), ["boot/1", "2030", "1,2", "4000"])

scene(3970.0, "boot/1 1000 1,2 4000\n")
expect("restart 30 s before the limit", m.restart_session(None), 0)
expect("... keeps the engine off until 15 s after it", engine["started"], [4000.0 + m.LIMIT_CLEARANCE])
expect("... and that start arms the limit again", rec.read_text().split(), ["boot/1", "4015", "1,2", "7015"])

scene(3990.0, "boot/1 1000 1,2 4000\n", on=False)
expect("an engine found off 10 s before the limit", m.restart_session(None), 0)
expect("... is started after the limit as well (here the usual gap is the longer wait)",
       engine["started"], [3990.0 + m.STOP_START_GAP])

scene(3890.0, "boot/1 1000 1,2 4000\n")
expect("restart 110 s before the limit: still held", m.restart_session(None), 0)
expect("... until 15 s after it", engine["started"], [4015.0])

scene(3870.0, "boot/1 1000 1,2 4000\n")
expect("restart 130 s before the limit: not held", m.restart_session(None), 0)
expect("... the usual gap, and the old due time stands", rec.read_text().split(), ["boot/1", "3900", "1,2", "4000"])

scene(3000.0, "boot/1 2900 1,2\n")          # a record from before the due time was kept
expect("old record, 100 s after its start", m.restart_session(None), 0)
expect("... the usual gap, the limit taken from its start", rec.read_text().split(), ["boot/1", "3030", "1,2", "5900"])

scene(4100.0, "boot/1 1000 1,2 4000\n", stuck=True)       # the limit ran out with the engine on
expect("an engine the modem has ended cannot be stopped: 2", m.restart_session(None), 2)
expect("... and is not started", engine["started"], [])

sys.exit(1 if failed else 0)
