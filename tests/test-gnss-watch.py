#!/usr/bin/env python3
"""Offline checks of gnss-watch.py: when it renews the GNSS session, and that it does so once.

No gpsd and no modem: the clock, the sample and the restart are replaced.  The watcher has to call
the restart 30 s before the modem's limit is due (the restart then keeps the engine off until the
limit has passed - 4g-gps-enable.py), never late, and not again for a due time it already acted on.
Run by tests/run-tests.sh (T9); exits non-zero if an expectation failed."""
import sys
sys.dont_write_bytecode = True      # never leave a __pycache__ in overlay/: it would ship
import importlib.util
import os
import pathlib
import tempfile

path = pathlib.Path(__file__).resolve().parent.parent / "overlay/usr/lib/uconsole-r01/gnss-watch.py"
spec = importlib.util.spec_from_file_location("gnss_watch", path)
w = importlib.util.module_from_spec(spec)
spec.loader.exec_module(w)

failed = 0


def expect(what, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"  not ok: {what}: got {got!r}, want {want!r}")


tmp = os.environ.get("UC_R01_TEST_TMP") or tempfile.mkdtemp(prefix="gnss-watch-test.")
rec = pathlib.Path(tmp) / "watch-gnss-session"
w.SESSION = str(rec)
w.STATE = str(pathlib.Path(tmp) / "watch-gnss-state")

rec.unlink(missing_ok=True)
expect("no record: no due time", w.limit_due(), None)
rec.write_text("boot/1 1000 1,2 4000\n")
expect("the due time comes from the record", w.limit_due(), 4000.0)
rec.write_text("boot/1 1000 1,2\n")
expect("a record without it: 3000 s after the start", w.limit_due(), 4000.0)
rec.write_text("nonsense\n")
expect("an unreadable record: no due time", w.limit_due(), None)

expect("long before the limit: the time until 30 s before it", w.renewal_in(1000.0, 4000.0, None), 2970.0)
expect("30 s before the limit: now", w.renewal_in(3970.0, 4000.0, None), 0.0)
expect("later, but before the limit: now", w.renewal_in(3995.0, 4000.0, None), 0.0)
expect("the limit has passed: nothing to do", w.renewal_in(4000.0, 4000.0, None), None)
expect("this due time was already acted on: nothing to do", w.renewal_in(3980.0, 4000.0, 4000.0), None)
expect("no due time: nothing to do", w.renewal_in(1000.0, None, None), None)
w.RENEW_LEAD = 0.0
expect("renewal switched off: nothing to do", w.renewal_in(1000.0, 4000.0, None), None)
w.RENEW_LEAD = 30.0


# --- the loop itself, on a simulated clock -------------------------------------------------------
class Done(Exception):
    pass


clock = [0.0]
end = [0.0]
calls = []


def fake_sleep(seconds):
    clock[0] += max(0.0, seconds)
    if clock[0] >= end[0]:
        raise Done


def fake_state():
    clock[0] += 7.0                 # a sample takes time
    return "weak", "3 sats with signal, best 20 dB-Hz, no fix yet"


def restart_works(due):
    """What 4g-gps-enable.py --restart does near the limit: off across it, a new record."""
    calls.append((clock[0], due))
    clock[0] = due + 20.0
    rec.write_text(f"boot/1 {int(clock[0])} 1,2 {int(clock[0]) + 3000}\n")


def restart_fails(due):
    calls.append((clock[0], due))   # the record stays as it was
    clock[0] += 5.0


def run(start, until, record, restart):
    clock[0], end[0] = start, until
    del calls[:]
    rec.write_text(record)
    w.renew_session = restart
    try:
        w.main()
    except Done:
        pass
    return list(calls)


w.time.time = lambda: clock[0]
w.time.sleep = fake_sleep
w.gps_state = fake_state
w.give_time = lambda: None
w.record = lambda state, detail: None
w.log = lambda msg: None
w.request_recovery = lambda reason: None
w.restart_gpsd = lambda reason: None

expect("three limits in a row: one restart each, 30 s before, never late",
       run(1000.0, 11000.0, "boot/1 1000 1,2 4000\n", restart_works),
       [(3970.0, 4000.0), (6990.0, 7020.0), (10010.0, 10040.0)])
expect("started with less than 30 s left: at once",
       run(3985.0, 4500.0, "boot/1 1000 1,2 4000\n", restart_works), [(3985.0, 4000.0)])
expect("started after the limit: no restart (the silent-stream path owns it)",
       run(4005.0, 5000.0, "boot/1 1000 1,2 4000\n", restart_works), [])
expect("a restart that fails is not repeated for the same due time",
       run(1000.0, 6000.0, "boot/1 1000 1,2 4000\n", restart_fails), [(3970.0, 4000.0)])
expect("no session on record: no restart",
       run(1000.0, 6000.0, "nonsense\n", restart_works), [])

sys.exit(1 if failed else 0)
