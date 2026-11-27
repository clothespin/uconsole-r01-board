#!/usr/bin/env python3
"""Predicted-orbit ("XTRA") assistance for the SIM7600's GNSS engine, and the USB personality guard.

Run by uconsole-4g-assist.service when the 4G stack starts, after the module is powered and
before the data and GNSS units:

  1. If the module is in its factory QMI personality (USB 1e0e:9001) it is switched to the RNDIS
     personality (1e0e:9011) the rest of the stack is built on.
  2. If there is something new to give the GNSS engine - a predicted-orbit file newer than the one
     it has, the place of the last fix - the module is taken through 1e0e:9001, where that can be
     injected, and back.  This adds about a minute and a half to that start.

  4g-assist.py            the unit's job, as above
  4g-assist.py --fetch    only refresh the cached orbit file if it is old (no modem involved);
                          uconsole-gnss-watch calls this while the stack runs
  4g-assist.py --guard    only step 1
  4g-assist.py --status   what is cached, what was injected, whether a seed position is kept
  4g-assist.py --check F  judge an orbit file offline

Why it works this way.  All of it was measured on 2026-11-26 on firmware LE20B04SIM7600G22:

* A predicted-orbit file is loaded by QMI LOC message 0x35 and by nothing else that works.  The
  modem's own loader (AT+CGPSXTRADATA?) sends the first part of the file to its engine, never the
  second, and leaves the AT interface dead until the module is power-cycled.  QMI exists only in
  the 9001 personality, the stack needs 9011 (there the modem finds the carrier's APN by itself),
  hence the round trip.  USB is back 18-25 s after each AT+CUSBPIDSWITCH.
* The modem takes the GPS week inside the file literally and refuses a file whose week is not the
  current one.  Qualcomm's three servers hand out, under the same names, files of different
  layouts, some with the true week and some with the week 1024 too low (they read as 2007).  So a
  file is judged by its header, never by its URL: header length 0x34, the length field, the
  checksum, layout 2 or 4 at offset 29 (the two this firmware loaded), and a validity start
  within the last few days.
* The header checksum (4 bytes at offset 7): the file with that field zeroed, zero-padded to a
  multiple of four bytes, taken as one big-endian number modulo x^31 + 0x0DEB2831 over GF(2).
  Worked out from 52 single-bit variations the modem was asked to check, and verified on three
  server files.
* A layout-2 file with the week 1024 too low was accepted after adding 1024 to its 69 week fields
  and recomputing the checksum.  That repair is kept as a fallback for a day on which no server
  has a true-week file.
* QMI must not be used too soon after the module comes up in 9001.  On 2026-11-27 an orbit file
  given within about 15 s of the enumeration was followed, three times out of four, by the module
  leaving the bus 25-35 s after it had appeared (a reset: its boot messages followed); given 50 s
  or more after the enumeration it was accepted seven times out of seven.  So the injection waits
  until the module has been up for GPS_QMI_SETTLE seconds (50), and a round trip takes about a
  minute and a half.
* With the time, such a file and a rough position the engine goes straight to a targeted deep
  search (satellites at 15-26 dB-Hz within 17 s on this board's antenna).  Without a position it
  only searches shallowly.  The orbit data survives the personality switch and a power cycle.

The position seed is the last fix rounded to a tenth of a degree, kept by uconsole-gnss-watch in
/var/lib/uconsole-r01/gnss-seed; GPS_SEED=0 switches that off.  The engine does not keep its
position across a power-off, so the seed has to be given at the start it is for: with every
orbit file, and - GPS_SEED_AT_START - by a round trip of its own when no assistance server is set
or no SIM is ready ("auto", the default), at every start ("always"), or not at all ("never").  GPS_XTRA=0 switches the orbit file
off (the personality guard still runs).  The file comes from Qualcomm's servers over plain HTTP,
as the modem itself would fetch it: the request tells them this address wants orbit data, and
nothing about where the device is.
"""
import glob
import hashlib
import json
import os
import pathlib
import select
import struct
import subprocess
import sys
import time
import urllib.request

AT_SH = "/usr/lib/uconsole-r01/at.sh"
# udev names (70-uconsole-4g.rules): never a kernel name.
AT_PORT = "/dev/sim7600/at"
NMEA_PORT = "/dev/sim7600/nmea"
QMI_PORT = "/dev/sim7600/qmi"
VENDOR, RNDIS, QMI = "1e0e", "9011", "9001"
USB_DEVICES = "/sys/bus/usb/devices"

CACHE = "/var/cache/uconsole-r01/xtra.bin"
CACHE_META = "/var/cache/uconsole-r01/xtra.json"
INJECTED = "/var/lib/uconsole-r01/xtra-injected.json"
SEED = "/var/lib/uconsole-r01/gnss-seed"

XTRA_ON = os.environ.get("GPS_XTRA", "1").strip() not in ("0", "no", "off", "")
SEED_ON = os.environ.get("GPS_SEED", "1").strip() not in ("0", "no", "off", "")
# The two that carried a true-week file of a layout this firmware loads on 2026-11-26 come first;
# the rest are there because which server serves what has not been stable.
URLS = os.environ.get("GPS_XTRA_URLS", " ".join(
    f"http://xtrapath{n}.izatcloud.net/{name}" for n, name in (
        (3, "xtra3grc.bin"), (2, "xtra2.bin"), (1, "xtra2.bin"),
        (1, "xtra3grc.bin"), (3, "xtra2.bin"), (2, "xtra3grc.bin")))).split()
FETCH_EVERY = float(os.environ.get("GPS_XTRA_FETCH_EVERY", str(24 * 3600)))    # refresh the cache
INJECT_EVERY = float(os.environ.get("GPS_XTRA_INJECT_EVERY", str(48 * 3600)))  # newer by this much
RETRY_AFTER = float(os.environ.get("GPS_XTRA_RETRY_AFTER", str(6 * 3600)))     # after a failure
# A file is good for 168 h from its validity start (the modem's own figure); one that has less
# than two days left is not worth a round trip.
FILE_MAX_AGE = 120 * 3600.0
SEED_MAX_AGE = float(os.environ.get("GPS_SEED_MAX_AGE", str(30 * 86400)))
# The engine forgets its position when the module is powered off (measured 2026-11-27: a deep
# search before a power cycle, a blind one after it), so a seed only helps if it is given at the
# start it is meant for.  "auto": make the round trip for the seed alone when the modem cannot be
# expected to get a position from its assistance server - none is set, or no SIM is ready;
# "always": at every start; "never": only when an orbit file is injected anyway.
SEED_AT_START = os.environ.get("GPS_SEED_AT_START", "auto").strip().lower()
SUPL_HOST = os.environ.get("GPS_SUPL_HOST", "supl.google.com").strip()

# How long the module has to have been up in 9001 before QMI is used (module docstring).
QMI_SETTLE = float(os.environ.get("GPS_QMI_SETTLE", "50"))

GPS_EPOCH = 315964800
WEEK = 604800
LAYOUTS = (2, 4)
# Layout 2 (34335 bytes on 2026-11-26): every place the GPS week is written.
WEEK_FIELDS_2 = [15, 21, 30] + [144 + 31 * k for k in range(32)] + [1160 + 66 * k for k in range(32)] + [3254, 3257]


def log(msg):
    print(msg, flush=True)


# --- the orbit file ---------------------------------------------------------------------------------

def _crc_table():
    table = []
    for i in range(256):
        c = i << 23
        for _ in range(8):
            c <<= 1
            if c >> 31:
                c ^= 0x8DEB2831
        table.append(c)
    return table


_CRC = _crc_table()


def checksum(data):
    """The header checksum the modem computes over a file (module docstring)."""
    d = data[:7] + b"\0\0\0\0" + data[11:]
    d += b"\0" * (-len(d) % 4)
    c = 0
    for b in d:
        c = ((c << 8) & 0x7FFFFFFF) ^ _CRC[c >> 23] ^ b
    return c


def header(data):
    """The header fields this script relies on; None if this is not an XTRA2/XTRA3 header."""
    if len(data) < 64 or data[1] != 0x34:
        return None
    week, ms = struct.unpack(">HI", data[21:27])
    return {"stored": struct.unpack(">I", data[7:11])[0],
            "length": struct.unpack(">I", data[11:15])[0],
            "week": week,
            "valid": GPS_EPOCH + week * WEEK + ms / 1000.0,     # GPS time; 18 s do not matter here
            "layout": data[29]}


def judge(data, now):
    """("ok" | "week-1024" | "bad", why).  "week-1024": a sound file whose week is 1024 too low."""
    h = header(data)
    if h is None:
        return "bad", "not an XTRA2/XTRA3 file"
    if h["length"] != len(data):
        return "bad", f"length field {h['length']} but {len(data)} bytes"
    if checksum(data) != h["stored"]:
        return "bad", "checksum does not match"
    if h["layout"] not in LAYOUTS:
        return "bad", f"layout {h['layout']} is not one this firmware loads"
    stamp = time.strftime("%Y-%m-%d %H:%M", time.gmtime(h["valid"]))
    age = now - h["valid"]
    if -3600 <= age <= FILE_MAX_AGE:
        return "ok", f"layout {h['layout']}, valid from {stamp} UTC"
    if -3600 <= age - 1024 * WEEK <= FILE_MAX_AGE:
        return "week-1024", f"layout {h['layout']}, week {h['week']} is 1024 too low"
    return "bad", f"valid from {stamp} UTC, which is not within the last {FILE_MAX_AGE / 3600:.0f} h"


def fix_week(data):
    """A layout-2 file with every week field raised by 1024 and the checksum redone; None if the
    file is not laid out the way the one this was measured on was."""
    h = header(data)
    if h is None or h["layout"] != 2 or len(data) <= max(WEEK_FIELDS_2) + 1:
        return None
    out = bytearray(data)
    for off in WEEK_FIELDS_2:
        if struct.unpack(">H", data[off:off + 2])[0] != h["week"]:
            return None
        out[off:off + 2] = struct.pack(">H", h["week"] + 1024)
    out[7:11] = struct.pack(">I", checksum(bytes(out)))
    return bytes(out)


def usable(data, now):
    """(file to inject or None, why, repaired?)"""
    verdict, why = judge(data, now)
    if verdict == "ok":
        return data, why, False
    if verdict == "week-1024":
        fixed = fix_week(data)
        if fixed is not None and judge(fixed, now)[0] == "ok":
            return fixed, why + " - corrected", True
        return None, why + " and this layout cannot be corrected", False
    return None, why, False


def download(url, seconds=10.0, limit=262144):
    with urllib.request.urlopen(url, timeout=seconds) as reply:
        return reply.read(limit + 1)[:limit]


def read_json(path):
    try:
        with open(path) as fh:
            value = json.load(fh)
        return value if isinstance(value, dict) else None
    except (OSError, ValueError):
        return None


def write_json(path, value):
    pathlib.Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{path}.new"
    with open(tmp, "w") as fh:
        json.dump(value, fh)
    os.replace(tmp, path)


def cached(now):
    """(bytes, meta) of a cached file that is still worth injecting, else (None, None)."""
    meta = read_json(CACHE_META)
    try:
        data = pathlib.Path(CACHE).read_bytes()
    except OSError:
        return None, None
    if meta is None or judge(data, now)[0] != "ok":
        return None, None
    return data, meta


def fetch(now, force=False, seconds=10.0):
    """Refresh the cache if it is older than FETCH_EVERY.  True if a usable file is cached after."""
    meta = read_json(CACHE_META)
    data, _ = cached(now)
    if data is not None and not force and now - meta.get("fetched", 0) < FETCH_EVERY:
        return True
    repaired_choice = None
    for url in URLS:
        try:
            raw = download(url, seconds)
        except Exception as exc:        # network errors of every kind: try the next server
            log(f"orbit file: {url}: {type(exc).__name__}")
            continue
        good, why, repaired = usable(raw, now)
        log(f"orbit file: {url}: {len(raw)} bytes, {why}")
        if good is None:
            continue
        choice = (good, {"fetched": now, "url": url, "valid": header(good)["valid"],
                         "layout": header(good)["layout"], "repaired": repaired,
                         "sha256": hashlib.sha256(good).hexdigest()})
        if not repaired:
            repaired_choice = None
            store(*choice)
            return True
        repaired_choice = repaired_choice or choice
    if repaired_choice:
        store(*repaired_choice)
        return True
    return data is not None


def store(data, meta):
    pathlib.Path(CACHE).parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{CACHE}.new"
    with open(tmp, "wb") as fh:
        fh.write(data)
    os.replace(tmp, CACHE)
    write_json(CACHE_META, meta)


# --- what to do at this start -------------------------------------------------------------------------

def read_seed(now):
    """(lat, lon, age in seconds) of the kept position, None if there is none worth using."""
    if not SEED_ON:
        return None
    try:
        when, lat, lon = pathlib.Path(SEED).read_text().split()[:3]
        when, lat, lon = float(when), float(lat), float(lon)
    except (OSError, ValueError):
        return None
    if not (-90 <= lat <= 90 and -180 <= lon <= 180) or not 0 <= now - when <= SEED_MAX_AGE:
        return None
    return lat, lon, now - when


def seed_uncertainty(age):
    """Metres to state for the seed: 30 km, whatever its age.

    Measured 2026-11-27, each in a fresh module session with the time and an orbit file: a seed
    stated with 30 km gives the deep search; 130 km, 500 km and 2000 km give the same blind
    search as no position at all.  And a 30 km seed that is 1500 km wrong costs about a minute:
    the engine searches deep in the wrong place, then widens by itself.  So an old seed is given
    as if it were fresh - right for a device that has not travelled, a minute lost for one that
    has - and SEED_MAX_AGE is when it stops being given."""
    return 30e3


def plan(now, cache_meta, injected, seed, seed_alone=False):
    """What a round trip through 9001 would inject at this start: (file?, seed?, why).

    The file: when a usable one is cached that is INJECT_EVERY newer than the one the engine was
    last given (or nothing was given).  The seed goes along with a file; ``seed_alone`` says
    whether it is worth a round trip of its own (seed_alone_wanted).  Nothing is tried for
    RETRY_AFTER after a round trip that failed."""
    last = injected or {}
    if now - last.get("failed", 0) < RETRY_AFTER:
        return False, False, "the last injection failed less than %.0f h ago" % (RETRY_AFTER / 3600)
    file, why = False, "orbit file switched off (GPS_XTRA=0)"
    if XTRA_ON:
        have = last.get("valid")
        if cache_meta is None:
            why = "no usable orbit file is cached yet"
        elif have is not None and cache_meta["valid"] - have < INJECT_EVERY:
            why = "the engine's orbit data is %.0f h older than the cached file" % (
                max(0.0, cache_meta["valid"] - have) / 3600)
        else:
            file, why = True, "orbit file valid from " + time.strftime(
                "%Y-%m-%d %H:%M UTC", time.gmtime(cache_meta["valid"]))
    if file:
        return True, seed is not None, why
    if seed is not None and seed_alone:
        return False, True, why + "; seed position only"
    return False, False, why


def sim_ready(seconds=12.0):
    """True once AT+CPIN? says READY; False if it says there is no SIM or says nothing useful in time."""
    deadline = time.time() + seconds
    while True:
        reply = at("AT+CPIN?", 2)
        if "READY" in reply:
            return True
        if "not inserted" in reply.lower() or time.time() > deadline:
            return False
        time.sleep(1)


def seed_alone_wanted():
    """(make a round trip for the seed alone?, why)"""
    if SEED_AT_START in ("always", "1", "yes", "on"):
        return True, "GPS_SEED_AT_START=always"
    if SEED_AT_START in ("never", "0", "no", "off"):
        return False, "GPS_SEED_AT_START=never"
    if not SUPL_HOST:
        return True, "no assistance server is set"
    if not sim_ready():
        return True, "no SIM is ready, so the assistance server cannot be reached"
    return False, "the assistance server is expected to supply a position"


# --- the module's USB personality ---------------------------------------------------------------------

def personality():
    """USB product id the module is enumerated with, None if it is not on the bus."""
    for path in glob.glob(USB_DEVICES + "/*/idVendor"):
        try:
            if pathlib.Path(path).read_text().strip() == VENDOR:
                return pathlib.Path(path).with_name("idProduct").read_text().strip()
        except OSError:
            continue
    return None


def at(command, seconds=3):
    try:
        return subprocess.run([AT_SH, command, str(seconds)], capture_output=True, text=True,
                              timeout=seconds + 30).stdout.strip()
    except (subprocess.TimeoutExpired, OSError) as exc:
        return f"({exc})"


def at_ready(seconds=40.0):
    deadline = time.time() + seconds
    while time.time() < deadline:
        if "OK" in at("AT", 2).split(" | "):
            return True
        time.sleep(2)
    return False


def switch_to(pid, names, seconds=90.0):
    """AT+CUSBPIDSWITCH to ``pid`` and wait for the names that personality has.  True on success."""
    started = time.time()
    said = at(f"AT+CUSBPIDSWITCH={pid},1,1", 4)
    deadline = started + seconds
    while time.time() < deadline:
        if personality() == pid and all(os.path.exists(n) for n in names):
            log(f"module is 1e0e:{pid} {time.time() - started:.0f} s after the switch command ({said})")
            return True
        time.sleep(1)
    log(f"module did not come back as 1e0e:{pid} within {seconds:.0f} s ({said}); it is "
        f"{personality() or 'not on USB'}")
    return False


def module_age():
    """Seconds since the module enumerated - since udev set up its AT node; None if unknown."""
    try:
        out = subprocess.run(["udevadm", "info", "-q", "property", "-n", AT_PORT],
                             capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for line in out.splitlines():
        if line.startswith("USEC_INITIALIZED="):
            try:
                return time.clock_gettime(time.CLOCK_MONOTONIC) - int(line.split("=", 1)[1]) / 1e6
            except ValueError:
                return None
    return None


def settle():
    """Wait until the module has been up for QMI_SETTLE seconds: given an orbit file sooner, it
    resets itself (module docstring)."""
    age = module_age()
    wait = QMI_SETTLE if age is None else QMI_SETTLE - age
    if wait > 0:
        log("module has been up for " + ("an unknown time" if age is None else f"{age:.0f} s") +
            f" - waiting {wait:.0f} s before using QMI")
        time.sleep(wait)


def to_rndis():
    """End in the personality the stack needs.  True if the module is there."""
    if personality() == RNDIS:
        return True
    for attempt in (1, 2):
        if at_ready() and switch_to(RNDIS, (AT_PORT, NMEA_PORT)):
            return True
        log(f"switch back to 1e0e:{RNDIS} failed (attempt {attempt})")
    return personality() == RNDIS


# --- QMI LOC, as much of it as this needs ---------------------------------------------------------------

LOC = 0x10
STATUS = {0: "SUCCESS", 1: "GENERAL_FAILURE", 2: "UNSUPPORTED", 3: "INVALID_PARAMETER", 4: "ENGINE_BUSY",
          5: "PHONE_OFFLINE", 6: "TIMEOUT", 7: "CONFIG_NOT_SUPPORTED", 8: "INSUFFICIENT_MEMORY"}
PART = 1024         # bytes of the file per message: the size every part was accepted with


def tlv(kind, payload):
    return struct.pack("<BH", kind, len(payload)) + payload


def orbit_parts(data):
    """The TLV blocks of message 0x35, one per part of the file."""
    chunks = [data[i:i + PART] for i in range(0, len(data), PART)]
    return [tlv(1, struct.pack("<I", len(data))) + tlv(2, struct.pack("<H", len(chunks))) +
            tlv(3, struct.pack("<H", n)) + tlv(4, struct.pack("<H", len(chunk)) + chunk)
            for n, chunk in enumerate(chunks, 1)]


def time_tlvs(now, uncertainty_ms=2000):
    return tlv(1, struct.pack("<Q", int(now * 1000))) + tlv(2, struct.pack("<I", uncertainty_ms))


def position_tlvs(lat, lon, uncertainty_m, now):
    return (tlv(0x10, struct.pack("<d", lat)) + tlv(0x11, struct.pack("<d", lon)) +
            tlv(0x12, struct.pack("<f", uncertainty_m)) + tlv(0x13, bytes([68])) +
            tlv(0x14, struct.pack("<I", 3)) + tlv(0x1B, struct.pack("<Q", int(now * 1000))) +
            tlv(0x1D, struct.pack("<I", 6)))


def parse_frame(buf):
    """(frame or None, rest).  A frame is (service, client, flags, transaction, message, {tlv: bytes})."""
    if len(buf) < 3:
        return None, buf
    need = 1 + struct.unpack_from("<H", buf, 1)[0]
    if len(buf) < need:
        return None, buf
    f, rest = buf[:need], buf[need:]
    service, client, body = f[4], f[5], f[6:]
    if service == 0:
        flags, tx, msg, length = struct.unpack_from("<BBHH", body, 0)
        p = 6
    else:
        flags, tx, msg, length = struct.unpack_from("<BHHH", body, 0)
        p = 7
    tlvs, stop = {}, p + length
    while p + 3 <= stop:
        kind, n = struct.unpack_from("<BH", body, p)
        tlvs[kind] = body[p + 3:p + 3 + n]
        p += 3 + n
    return (service, client, flags, tx, msg, tlvs), rest


class Qmi:
    """A raw QMUX client on the module's QMI node: one LOC client, requests and their indications."""

    def __init__(self, port=QMI_PORT):
        self.fd = os.open(port, os.O_RDWR | os.O_NONBLOCK)
        self.buf, self.tx, self.cid, self.pending = b"", 0, None, []

    def close(self):
        try:
            if self.cid is not None:
                self._ctl(0x0023, tlv(1, bytes([LOC, self.cid])))
        except OSError:
            pass
        finally:
            try:
                os.close(self.fd)
            except OSError:
                pass

    def _write(self, service, client, sdu):
        os.write(self.fd, struct.pack("<BHBBB", 1, 5 + len(sdu), 0, service, client) + sdu)

    def _frame(self, seconds):
        end = time.time() + seconds
        while True:
            frame, self.buf = parse_frame(self.buf)
            if frame is not None:
                return frame
            left = end - time.time()
            if left <= 0:
                return None
            if select.select([self.fd], [], [], left)[0]:
                try:
                    self.buf += os.read(self.fd, 8192)
                except BlockingIOError:
                    pass

    def _ctl(self, msg, tlvs):
        self.tx = (self.tx % 250) + 1
        self._write(0, 0, struct.pack("<BBHH", 0, self.tx, msg, len(tlvs)) + tlvs)
        end = time.time() + 5
        while time.time() < end:
            f = self._frame(end - time.time())
            if f and f[0] == 0 and f[2] == 1 and f[3] == self.tx and f[4] == msg:
                return f[5]
        return None

    def open_loc(self):
        """Allocate a LOC client.  False while the modem's QMI side is not answering yet."""
        reply = self._ctl(0x0022, tlv(1, bytes([LOC])))
        if not reply or struct.unpack("<HH", reply.get(2, b"\1\0\0\0"))[0] or len(reply.get(1, b"")) < 2:
            return False
        self.cid = reply[1][1]
        return True

    def call(self, msg, tlvs=b"", seconds=15.0):
        """Request and its indication: the indication's status as text, and its TLVs."""
        self.tx = (self.tx % 60000) + 1
        self._write(LOC, self.cid, struct.pack("<BHHH", 0, self.tx, msg, len(tlvs)) + tlvs)
        end = time.time() + seconds
        answered, indication = False, None
        while time.time() < end:
            if answered and indication is not None:
                code = struct.unpack("<I", indication[1])[0] if 1 in indication else -1
                return STATUS.get(code, f"status {code}"), indication
            f = self._frame(end - time.time())
            if not f or f[0] != LOC:
                continue
            if f[2] == 2 and f[3] == self.tx:
                status, error = struct.unpack("<HH", f[5].get(2, b"\0\0\0\0"))
                if status:
                    return f"request refused (QMI error {error})", None
                answered = True
            elif f[2] == 4 and f[4] == msg:
                indication = f[5]       # normally after the response, but either order is taken
        if answered and indication is not None:
            code = struct.unpack("<I", indication[1])[0] if 1 in indication else -1
            return STATUS.get(code, f"status {code}"), indication
        return ("accepted, no indication" if answered else "no answer"), None


def inject(data, seed, now):
    """In the 9001 personality: give the engine the time, and the file and the seed if given.
    Returns (everything that was to be given was accepted?, text)."""
    q, opened = None, False
    deadline = time.time() + 75
    while time.time() < deadline and not opened:
        try:
            q = Qmi()
            opened = q.open_loc()
        except OSError:
            opened = False
        if not opened:
            if q is not None:
                try:
                    os.close(q.fd)
                except OSError:
                    pass
                q = None
            time.sleep(3)
    if not opened:
        return False, "QMI did not answer within 75 s"
    said, accepted = [], data is None
    try:
        said.append("time " + q.call(0x0038, time_tlvs(now))[0])
        if data is not None:
            parts = orbit_parts(data)
            last = "?"
            for n, block in enumerate(parts, 1):
                last, _ = q.call(0x0035, block, 20)
                if last != "SUCCESS":
                    said.append(f"file part {n}/{len(parts)} {last}")
                    break
            else:
                accepted = True
                said.append(f"file {len(data)} bytes in {len(parts)} parts SUCCESS")
            status, ind = q.call(0x0037)
            if ind and len(ind.get(0x10, b"")) >= 10:
                start, hours = struct.unpack("<QH", ind[0x10][:10])
                # Only a plausible answer is worth printing: when the engine already held orbit
                # data, this query has returned a start in 1980 and thousands of hours.
                if abs(start - now) < 10 * 86400 and 0 < hours <= 200:
                    said.append("engine reports orbit data valid from " + time.strftime(
                        "%Y-%m-%d %H:%M UTC", time.gmtime(start)) + f" for {hours} h")
        if seed is not None:
            lat, lon, age = seed
            unc = seed_uncertainty(age)
            result = q.call(0x0039, position_tlvs(lat, lon, unc, now))[0]
            said.append(f"seed position ({age / 3600:.1f} h old, {unc / 1000:.0f} km) {result}")
            accepted = accepted and result == "SUCCESS"
        return accepted, "; ".join(said)
    except OSError as exc:
        # The module left the bus in the middle of it (seen once, 2026-11-27 08:28:54: ENODEV on
        # the QMI node 20 s into an injection).  Whatever the reason, the caller's next step is
        # the same: get the module back into the personality the stack needs.
        said.append(f"the QMI node went away during the injection ({exc.strerror or exc})")
        return False, "; ".join(said)
    finally:
        q.close()


# --- commands -------------------------------------------------------------------------------------------

def fetch_bounded(seconds=12):
    """Refresh the cache in a child process that is killed after ``seconds``: at a start of the
    stack there may be no network at all, and a name lookup can hang far longer than a socket
    timeout allows for."""
    try:
        out = subprocess.run([sys.executable, os.path.abspath(__file__), "--fetch"],
                             capture_output=True, text=True, timeout=seconds)
        for line in out.stdout.splitlines():
            log(line)
    except subprocess.TimeoutExpired:
        log(f"orbit file: no server answered within {seconds} s - using what is cached")
    except OSError as exc:
        log(f"orbit file: {exc}")


def clock_ok():
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return False
    return out == "yes"


def start():
    now = time.time()
    pid = personality()
    if pid is None:
        log("module is not on USB - nothing to do")
        return 0
    if pid not in (RNDIS, QMI):
        log(f"module is 1e0e:{pid}, a personality this stack does not know - leaving it alone")
        return 0
    do_file, do_seed, why = False, False, "system clock is not NTP-synchronised"
    if clock_ok():
        if XTRA_ON:
            fetch_bounded()
        data, meta = cached(now)
        seed = read_seed(now)
        do_file, do_seed, why = plan(now, meta, read_json(INJECTED), seed)
        if not do_file and seed is not None and "failed" not in why:
            alone, reason = seed_alone_wanted()
            do_file, do_seed, why = plan(now, meta, read_json(INJECTED), seed, seed_alone=alone)
            why += f" ({reason})"
    if not (do_file or do_seed):
        log(f"nothing to inject at this start: {why}")
        if pid == QMI:
            log(f"module is in 1e0e:{QMI} - switching it to 1e0e:{RNDIS}")
        return 0 if to_rndis() else 1
    log(f"injecting: {why}" + (", with the seed position" if do_file and do_seed else ""))
    if pid == RNDIS and not (at_ready() and switch_to(QMI, (QMI_PORT, AT_PORT))):
        log("could not reach the QMI personality - no injection at this start")
        return 0 if to_rndis() else 1
    settle()
    accepted, text = inject(data if do_file else None, seed if do_seed else None, time.time())
    log(text)
    record = read_json(INJECTED) or {}
    if not accepted:
        record["failed"] = now
        record["why"] = text[-200:]
        write_json(INJECTED, record)
    elif do_file:
        write_json(INJECTED, {"at": now, "valid": meta["valid"], "sha256": meta["sha256"], "url": meta.get("url")})
    return 0 if to_rndis() else 1


def status():
    now = time.time()
    data, meta = cached(now)
    stamp = lambda t: time.strftime("%Y-%m-%d %H:%M UTC", time.gmtime(t))        # noqa: E731
    print(f"module: {('1e0e:' + personality()) if personality() else 'not on USB'}")
    print("cached file: " + (f"layout {meta['layout']}, valid from {stamp(meta['valid'])}, fetched "
                             f"{stamp(meta['fetched'])}" + (", week corrected" if meta.get("repaired") else "")
                             if data is not None else "none that is usable"))
    last = read_json(INJECTED)
    print("injected: " + (f"file valid from {stamp(last['valid'])}, at {stamp(last['at'])}"
                          if last and "valid" in last else "nothing on record") +
          (f"; last failure {stamp(last['failed'])}" if last and "failed" in last else ""))
    seed = read_seed(now)
    print("seed position: " + (f"kept, {seed[2] / 3600:.1f} h old" if seed else
                               "none" if SEED_ON else "switched off (GPS_SEED=0)"))
    do_file, do_seed, why = plan(now, meta, last, seed)
    print("at the next start: " + ("inject, " if do_file else "") + why +
          ("" if do_file or seed is None else f"; seed-only round trips: GPS_SEED_AT_START={SEED_AT_START}"))
    return 0


def main(argv):
    if argv == ["--fetch"]:
        if not XTRA_ON:
            return 0
        return 0 if fetch(time.time()) else 1
    if argv == ["--guard"]:
        if personality() is None:
            return 0
        return 0 if to_rndis() else 1
    if argv == ["--status"]:
        return status()
    if len(argv) == 2 and argv[0] == "--check":
        data = pathlib.Path(argv[1]).read_bytes()
        good, why, repaired = usable(data, time.time())
        print(f"{argv[1]}: {len(data)} bytes, {why}: " + ("usable" if good is not None else "NOT usable"))
        return 0 if good is not None else 1
    if argv:
        print(__doc__, file=sys.stderr)
        return 64
    return start()


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
