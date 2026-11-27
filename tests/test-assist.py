#!/usr/bin/env python3
"""Offline checks of 4g-assist.py: judging and repairing an orbit file, the decision whether to
inject at a start, the QMI messages, and the order of events of a start.

No modem and no network.  The orbit files here are synthetic (a header and week fields in the
places the real layout has them): Qualcomm's files are not ours to ship.  The same code was run
against the real ones in the lab on 2026-11-27: its verdicts matched what the modem had accepted
and refused the day before, and its repair of a week-1024 file was byte-identical to the file the
modem accepted (sha256 edbd6d6a...).  The checksum values below pin that implementation.
Run by tests/run-tests.sh (T10); exits non-zero if an expectation failed."""
import sys
sys.dont_write_bytecode = True      # never leave a __pycache__ in overlay/: it would ship
import importlib.util
import os
import pathlib
import socket
import struct
import tempfile

path = pathlib.Path(__file__).resolve().parent.parent / "overlay/usr/lib/uconsole-r01/4g-assist.py"
spec = importlib.util.spec_from_file_location("assist", path)
a = importlib.util.module_from_spec(spec)
spec.loader.exec_module(a)

failed = 0


def expect(what, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"  not ok: {what}: got {repr(got)[:200]}, want {repr(want)[:200]}")


a.log = lambda msg: None
tmp = pathlib.Path(os.environ.get("UC_R01_TEST_TMP") or tempfile.mkdtemp(prefix="assist-test."))

# --- the checksum: known answers, one per padding case ---------------------------------------------
pattern = lambda n: bytes((i * 7 + 3) & 0xFF for i in range(n))       # noqa: E731
expect("checksum, length 3 mod 4", a.checksum(pattern(67)), 0x1A7EFAC8)
expect("checksum, length 0 mod 4", a.checksum(pattern(64)), 0x68E75331)
expect("checksum, length 1 mod 4", a.checksum(pattern(65)), 0x1AB42BC8)
expect("checksum, 1000 bytes", a.checksum(pattern(1000)), 0x0459DF8D)
with_field = bytearray(pattern(67)); with_field[7:11] = b"\xff\xff\xff\xff"
expect("the checksum field itself is left out", a.checksum(bytes(with_field)), 0x1A7EFAC8)

# --- judging a file ----------------------------------------------------------------------------------
NOW = 1795780800.0                      # 2026-11-27 12:00:00 UTC
WEEK_NOW = int((NOW - a.GPS_EPOCH) // a.WEEK)


def make(week, ms, layout=2, size=3400):
    """A file with a sound header and the week written where layout 2 has it."""
    d = bytearray(pattern(size))
    d[0], d[1] = 0x01, 0x34
    d[11:15] = struct.pack(">I", size)
    d[15:21] = struct.pack(">HI", week, ms)
    d[21:27] = struct.pack(">HI", week, ms)
    d[29] = layout
    for off in a.WEEK_FIELDS_2:
        d[off:off + 2] = struct.pack(">H", week)
    d[7:11] = struct.pack(">I", a.checksum(bytes(d)))
    return bytes(d)


MS = int((NOW - 3 * 3600 - (a.GPS_EPOCH + WEEK_NOW * a.WEEK)) * 1000)      # valid from three hours ago
good = make(WEEK_NOW, MS)
expect("a current file", a.judge(good, NOW)[0], "ok")
expect("... of the other layout this firmware loads", a.judge(make(WEEK_NOW, MS, layout=4), NOW)[0], "ok")
expect("... five days on it is still injected", a.judge(good, NOW + 116 * 3600)[0], "ok")
expect("... later it is too old", a.judge(good, NOW + 118 * 3600)[0], "bad")
expect("a file from the future", a.judge(good, NOW - 5 * 3600)[0], "bad")
expect("a layout this firmware does not load", a.judge(make(WEEK_NOW, MS, layout=6), NOW)[0], "bad")
flipped = bytearray(good); flipped[2000] ^= 0x10
expect("one flipped bit", a.judge(bytes(flipped), NOW), ("bad", "checksum does not match"))
expect("a truncated file", a.judge(good[:-1], NOW)[0], "bad")
old_header = bytearray(good); old_header[1] = 0x1B
expect("the old header (XTRA1)", a.judge(bytes(old_header), NOW), ("bad", "not an XTRA2/XTRA3 file"))
expect("too short to be a file", a.judge(b"\x01\x34" + bytes(10), NOW)[0], "bad")

# --- the week 1024 too low ---------------------------------------------------------------------------
low = make(WEEK_NOW - 1024, MS)
expect("a sound file with the week 1024 too low", a.judge(low, NOW)[0], "week-1024")
fixed, why, repaired = a.usable(low, NOW)
expect("... is corrected", (a.judge(fixed, NOW)[0], repaired), ("ok", True))
expect("... into exactly the file with the true week", fixed, good)
expect("... 69 week fields and the checksum change", sum(x != y for x, y in zip(low, fixed)), 69 + 4)
expect("a current file is used as it is", a.usable(good, NOW)[::2], (good, False))
expect("layout 4 with the week too low cannot be corrected", a.usable(make(WEEK_NOW - 1024, MS, layout=4), NOW)[0], None)
odd = bytearray(low); odd[a.WEEK_FIELDS_2[40]] ^= 0x01; odd[7:11] = struct.pack(">I", a.checksum(bytes(odd)))
expect("a week field that does not hold the week: no correction", a.fix_week(bytes(odd)), None)
expect("... so the file is not used", a.usable(bytes(odd), NOW)[0], None)

# --- the cache -----------------------------------------------------------------------------------------
a.CACHE, a.CACHE_META = str(tmp / "xtra.bin"), str(tmp / "xtra.json")
a.INJECTED, a.SEED = str(tmp / "xtra-injected.json"), str(tmp / "gnss-seed")
served = {}
calls = []


def fake_download(url, seconds=10.0, limit=262144):
    calls.append(url)
    if url not in served:
        raise OSError("unreachable")
    return served[url]


a.download = fake_download
a.URLS = ["http://one.example/a", "http://two.example/b", "http://three.example/c"]
expect("nothing reachable, nothing cached", a.fetch(NOW), False)
served["http://one.example/a"] = low
served["http://two.example/b"] = make(WEEK_NOW, MS, layout=6)
expect("only a week-1024 file is on offer: it is corrected and kept", a.fetch(NOW), True)
expect("... marked as repaired", a.read_json(a.CACHE_META)["repaired"], True)
served["http://three.example/c"] = make(WEEK_NOW, MS, layout=4)
del calls[:]
expect("a fresh cache is not fetched again", (a.fetch(NOW + 3600), calls), (True, []))
expect("after a day it is, and a true-week file is preferred to a corrected one",
       (a.fetch(NOW + 25 * 3600), a.read_json(a.CACHE_META)["url"], a.read_json(a.CACHE_META)["repaired"]),
       (True, "http://three.example/c", False))
served.clear()
expect("servers gone: the cached file is still good", a.fetch(NOW + 50 * 3600), True)
expect("... until it is too old", a.fetch(NOW + 130 * 3600), False)
expect("cached(): nothing usable then", a.cached(NOW + 130 * 3600), (None, None))

# --- the seed position -----------------------------------------------------------------------------------
pathlib.Path(a.SEED).write_text(f"{NOW - 7200:.0f} 12.3 -45.6\n")
expect("a seed two hours old", a.read_seed(NOW), (12.3, -45.6, 7200.0))
expect("... is given with 30 km, the only value that was seen to help", a.seed_uncertainty(7200.0), 30e3)
expect("a fresh seed and a week-old one alike", (a.seed_uncertainty(0.0), a.seed_uncertainty(7 * 86400.0)), (30e3, 30e3))
expect("a seed older than the limit is not used", a.read_seed(NOW + a.SEED_MAX_AGE + 1), None)
pathlib.Path(a.SEED).write_text("yesterday here there\n")
expect("an unreadable seed", a.read_seed(NOW), None)
pathlib.Path(a.SEED).write_text(f"{NOW:.0f} 91.0 0.0\n")
expect("a seed that is not a place", a.read_seed(NOW), None)
pathlib.Path(a.SEED).write_text(f"{NOW - 60:.0f} 12.3 -45.6\n")
a.SEED_ON = False
expect("seed switched off", a.read_seed(NOW), None)
a.SEED_ON = True

# --- whether a start injects ---------------------------------------------------------------------------
META = {"valid": NOW - 3 * 3600, "sha256": "x", "url": "u"}
SEEDV = (12.3, -45.6, 60.0)
expect("nothing cached", a.plan(NOW, None, None, SEEDV)[:2], (False, False))
expect("first time: the file, and the seed with it", a.plan(NOW, META, None, SEEDV)[:2], (True, True))
expect("first time, no seed kept", a.plan(NOW, META, None, None)[:2], (True, False))
expect("the engine has this very file", a.plan(NOW, META, {"valid": META["valid"]}, SEEDV)[:2], (False, False))
expect("the cached file is a day newer: not yet",
       a.plan(NOW, META, {"valid": META["valid"] - 24 * 3600}, SEEDV)[:2], (False, False))
expect("two days newer: inject", a.plan(NOW, META, {"valid": META["valid"] - 48 * 3600}, SEEDV)[:2], (True, True))
expect("the last attempt failed an hour ago", a.plan(NOW, META, {"failed": NOW - 3600}, SEEDV)[:2], (False, False))
expect("... seven hours ago: try again", a.plan(NOW, META, {"failed": NOW - 7 * 3600}, SEEDV)[:2], (True, True))
HAVE = {"valid": META["valid"]}
expect("nothing new, but the seed is worth a round trip of its own", a.plan(NOW, META, HAVE, SEEDV, True)[:2], (False, True))
expect("... which needs a seed", a.plan(NOW, META, HAVE, None, True)[:2], (False, False))
expect("... and is not tried right after a failure",
       a.plan(NOW, META, {"valid": META["valid"], "failed": NOW - 60}, SEEDV, True)[:2], (False, False))
expect("no file cached, seed alone", a.plan(NOW, None, None, SEEDV, True)[:2], (False, True))
a.XTRA_ON = False
expect("orbit file switched off", a.plan(NOW, META, None, SEEDV)[:2], (False, False))
expect("... the seed can still go alone", a.plan(NOW, META, None, SEEDV, True)[:2], (False, True))
a.XTRA_ON = True

# --- is the seed worth a round trip of its own? -----------------------------------------------------
replies = {"AT+CPIN?": "+CPIN: READY | OK"}
real_at = a.at
a.at = lambda command, seconds=3: replies.get(command, "OK")
a.time.sleep = lambda s: None
a.SEED_AT_START, a.SUPL_HOST = "auto", "supl.example"
expect("a server is set and the SIM is ready: no", a.seed_alone_wanted()[0], False)
replies["AT+CPIN?"] = "+CME ERROR: SIM not inserted"
expect("no SIM: yes", a.seed_alone_wanted()[0], True)
replies["AT+CPIN?"] = "+CPIN: READY | OK"
a.SUPL_HOST = ""
expect("no assistance server set: yes", a.seed_alone_wanted()[0], True)
a.SUPL_HOST = "supl.example"
a.SEED_AT_START = "always"
expect("always", a.seed_alone_wanted()[0], True)
a.SEED_AT_START = "never"
replies["AT+CPIN?"] = "+CME ERROR: SIM not inserted"
expect("never, even without a SIM", a.seed_alone_wanted()[0], False)
a.SEED_AT_START = "auto"
a.at = real_at

# --- the QMI messages ------------------------------------------------------------------------------------
parts = a.orbit_parts(pattern(2500))
expect("2500 bytes go in three parts", len(parts), 3)
expect("part 1: total size, part count, part number, 1024 bytes",
       parts[0][:22], bytes.fromhex("010400c4090000" "0202000300" "0302000100" "0402040004"))
expect("... followed by the bytes themselves", parts[0][22:], pattern(2500)[:1024])
expect("the last part carries the rest", (parts[2][12:17], len(parts[2])), (bytes.fromhex("0302000300"), 22 + 452))
expect("the time message", a.time_tlvs(1795780800.5), bytes.fromhex("010800") + struct.pack("<Q", 1795780800500)
       + bytes.fromhex("020400d0070000"))
pos = a.position_tlvs(12.3, -45.6, 30000.0, NOW)
expect("the position message: latitude, longitude, uncertainty", (struct.unpack_from("<d", pos, 3)[0],
       struct.unpack_from("<d", pos, 14)[0], struct.unpack_from("<f", pos, 25)[0]), (12.3, -45.6, 30000.0))


def frame(service, client, flags, tx, msg, tlvs):
    body = (struct.pack("<BBHH", flags, tx, msg, len(tlvs)) if service == 0
            else struct.pack("<BHHH", flags, tx, msg, len(tlvs))) + tlvs
    return struct.pack("<BHBBB", 1, 5 + len(body), 0x80, service, client) + body


ind = frame(a.LOC, 7, 4, 0, 0x35, a.tlv(1, struct.pack("<I", 0)))
expect("half a frame is not a frame", a.parse_frame(ind[:9]), (None, ind[:9]))
expect("a whole one is, and what follows is kept",
       a.parse_frame(ind + b"\x01\x02"), ((a.LOC, 7, 4, 0, 0x35, {1: b"\0\0\0\0"}), b"\x01\x02"))

# ... and the client, against the other end of a socket that plays the modem
ours, modem = socket.socketpair()
q = a.Qmi.__new__(a.Qmi)
q.fd, q.buf, q.tx, q.cid, q.pending = ours.fileno(), b"", 0, None, []
modem.send(frame(0, 0, 1, 1, 0x0022, a.tlv(2, b"\0\0\0\0") + a.tlv(1, bytes([a.LOC, 7]))))
expect("a LOC client is allocated", (q.open_loc(), q.cid), (True, 7))
modem.recv(4096)
ok = a.tlv(2, b"\0\0\0\0")
# the transaction counter is shared with the control channel: the allocation was 1
modem.send(frame(a.LOC, 7, 2, 2, 0x35, ok) + frame(a.LOC, 7, 4, 0, 0x2B, a.tlv(1, b"\1\0\0\0"))
           + frame(a.LOC, 7, 4, 0, 0x35, a.tlv(1, struct.pack("<I", 0))))
expect("request, an unrelated indication, then its own: SUCCESS", q.call(0x35, parts[0], 2)[0], "SUCCESS")
sent = modem.recv(8192)
expect("what went out is one QMUX frame for LOC carrying part 1",
       (sent[0], struct.unpack_from("<H", sent, 1)[0], sent[4], sent[5], sent[13:]),
       (1, len(sent) - 1, a.LOC, 7, parts[0]))
modem.send(frame(a.LOC, 7, 2, 3, 0x35, ok) + frame(a.LOC, 7, 4, 0, 0x35, a.tlv(1, struct.pack("<I", 3))))
expect("the modem's refusal of a file is reported by name", q.call(0x35, parts[1], 2)[0], "INVALID_PARAMETER")
modem.send(frame(a.LOC, 7, 2, 4, 0x38, a.tlv(2, struct.pack("<HH", 1, 17))))
expect("a refused request", q.call(0x38, b"", 2)[0], "request refused (QMI error 17)")
expect("silence", q.call(0x38, b"", 0.3)[0], "no answer")
modem.send(frame(a.LOC, 7, 4, 0, 0x39, a.tlv(1, struct.pack("<I", 0))) + frame(a.LOC, 7, 2, 6, 0x39, ok))
expect("the indication ahead of the response is not lost", q.call(0x39, b"", 2)[0], "SUCCESS")
modem.send(frame(a.LOC, 7, 2, 7, 0x39, ok))
expect("a response with no indication after it", q.call(0x39, b"", 0.4)[0], "accepted, no indication")
ours.close(); modem.close()

# ... and when the modem leaves the bus in the middle of an injection (seen once on the device)
real_qmi = a.Qmi


class Vanishing:
    """A QMI node that takes the time and two parts of the file, then is gone."""
    calls = 0

    def open_loc(self):
        return True

    def call(self, msg, tlvs=b"", seconds=15.0):
        Vanishing.calls += 1
        if Vanishing.calls > 3:
            raise OSError(19, "No such device")
        return "SUCCESS", {}

    def close(self):
        pass


a.Qmi = Vanishing
accepted, text = a.inject(pattern(5000), None, NOW)
expect("the QMI node disappears during the file: reported, not raised",
       (accepted, "went away" in text, "No such device" in text), (False, True, True))
a.Qmi = real_qmi

# --- the module's personality ----------------------------------------------------------------------------
a.USB_DEVICES = str(tmp / "usb")
expect("no module on the bus", a.personality(), None)
for name, vendor, product in (("1-1", "1d6b", "0002"), ("1-1.3", "1e0e", "9011")):
    (tmp / "usb" / name).mkdir(parents=True)
    (tmp / "usb" / name / "idVendor").write_text(vendor + "\n")
    (tmp / "usb" / name / "idProduct").write_text(product + "\n")
expect("the module's product id", a.personality(), "9011")

# --- the wait before QMI is used ------------------------------------------------------------------------
slept = []
a.time.sleep = lambda seconds: slept.append(round(seconds))
for age, want in ((12.0, [38]), (None, [50]), (80.0, []), (50.0, [])):
    del slept[:]
    a.module_age = lambda age=age: age
    a.settle()
    expect(f"module up for {age} s: the wait before QMI", slept, want)

# --- a start, with the modem and the clock replaced ----------------------------------------------------
events = []
state = {"pid": "9011", "clock": True, "inject": (True, "time SUCCESS; file SUCCESS"), "alone": False}


def fake_switch(pid, names, seconds=90.0):
    events.append(f"switch {pid}")
    state["pid"] = pid
    return True


def fake_inject(data, seed, now):
    events.append("inject " + " + ".join(n for n, v in (("file", data), ("seed", seed)) if v))
    return state["inject"]


a.personality = lambda: state["pid"]
a.at_ready = lambda seconds=40.0: True
a.switch_to = fake_switch
a.inject = fake_inject
a.clock_ok = lambda: state["clock"]
a.seed_alone_wanted = lambda: (state["alone"], "as the test says")
a.settle = lambda: events.append("settle")
a.fetch_bounded = lambda seconds=12: a.fetch(NOW)       # the child process is the same call
a.time.time = lambda: NOW
served["http://three.example/c"] = make(WEEK_NOW, MS, layout=4)


def run(pid="9011", clock=True, inject=(True, "ok"), injected=None, seed=True, alone=False):
    del events[:]
    state.update(pid=pid, clock=clock, inject=inject, alone=alone)
    for p in (a.INJECTED, a.SEED, a.CACHE, a.CACHE_META):
        pathlib.Path(p).unlink(missing_ok=True)
    if injected is not None:
        a.write_json(a.INJECTED, injected)
    if seed:
        pathlib.Path(a.SEED).write_text(f"{NOW - 60:.0f} 12.3 -45.6\n")
    return a.start(), list(events), state["pid"], a.read_json(a.INJECTED)


rc, ev, pid, rec = run()
expect("first start in 9011: to 9001, inject, back", (rc, ev, pid),
       (0, ["switch 9001", "settle", "inject file + seed", "switch 9011"], "9011"))
expect("... and what was injected is on record", (rec["valid"], "failed" in rec), (NOW - 3 * 3600, False))
rc, ev, pid, rec = run(injected={"at": NOW - 3600, "valid": NOW - 3 * 3600})
expect("the engine already has this file: the module is not touched", (rc, ev, pid), (0, [], "9011"))
rc, ev, pid, rec = run(injected={"at": NOW - 3600, "valid": NOW - 3 * 3600}, alone=True)
expect("... unless the seed is wanted at every start: a round trip for the seed alone", (rc, ev, pid),
       (0, ["switch 9001", "settle", "inject seed", "switch 9011"], "9011"))
expect("... which leaves the record of the file as it was", rec, {"at": NOW - 3600, "valid": NOW - 3 * 3600})
rc, ev, pid, rec = run(injected={"at": NOW - 3600, "valid": NOW - 3 * 3600}, alone=True, seed=False)
expect("... and does not happen without a seed", (rc, ev, pid), (0, [], "9011"))
rc, ev, pid, rec = run(injected={"at": NOW - 3600, "valid": NOW - 3 * 3600}, alone=True, inject=(False, "QMI did not answer"))
expect("a seed round trip that fails is on record too", (ev, rec.get("failed"), rec.get("valid")),
       (["switch 9001", "settle", "inject seed", "switch 9011"], NOW, NOW - 3 * 3600))
rc, ev, pid, rec = run(pid="9001", injected={"at": NOW - 3600, "valid": NOW - 3 * 3600})
expect("module found in 9001, nothing to inject: only switched back", (rc, ev, pid), (0, ["switch 9011"], "9011"))
rc, ev, pid, rec = run(pid="9001", seed=False)
expect("module found in 9001 with a file to give: injected on the way", (rc, ev, pid),
       (0, ["settle", "inject file", "switch 9011"], "9011"))
rc, ev, pid, rec = run(inject=(False, "file part 34/34 INVALID_PARAMETER"))
expect("a refused file: back to 9011 all the same", (rc, ev, pid),
       (0, ["switch 9001", "settle", "inject file + seed", "switch 9011"], "9011"))
expect("... and the failure is on record, so the next starts do not repeat it", rec.get("failed"), NOW)
rc, ev, pid, rec = run(clock=False)
expect("no trustworthy clock: no injection", (rc, ev, pid), (0, [], "9011"))
rc, ev, pid, rec = run(pid="9001", clock=False)
expect("... but a module in 9001 is still switched back", (rc, ev, pid), (0, ["switch 9011"], "9011"))
rc, ev, pid, rec = run(pid=None)
expect("module off: nothing happens", (rc, ev), (0, []))
rc, ev, pid, rec = run(pid="9003")
expect("an unknown personality is left alone", (rc, ev, pid), (0, [], "9003"))
a.switch_to = lambda pid, names, seconds=90.0: events.append(f"switch {pid} FAILED") or False
rc, ev, pid, rec = run()
expect("the switch to 9001 does not happen: no injection, exit 0 because the module is still 9011",
       (rc, ev, pid), (0, ["switch 9001 FAILED"], "9011"))
rc, ev, pid, rec = run(pid="9001", injected={"at": NOW - 3600, "valid": NOW - 3 * 3600})
expect("stuck in 9001: two attempts, then exit 1", (rc, ev, pid),
       (1, ["switch 9011 FAILED", "switch 9011 FAILED"], "9001"))

sys.exit(1 if failed else 0)
