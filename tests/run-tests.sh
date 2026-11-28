#!/usr/bin/env bash
# Tests for the overlay, the manifest and the installer. Needs no board and no root; works in a
# scratch directory that is removed afterwards.
#
#   tests/run-tests.sh [--lab-rootfs <captured rootfs dir>]
#
# Scratch: $UC_R01_SCRATCH, else `.scratch` next to this repo (not /tmp by default: on the build
# host /tmp is a tmpfs with a per-user quota that has killed long runs).
#
# --lab-rootfs (or $UC_R01_LAB_ROOTFS) names a rootfs captured off a card; T4 then diffs every
# shipped path against it. There is no default any more: the capture in the lab tree was the
# reference while the overlay was being lifted out of it (2026-11-23, 94/94 identical), and it has
# not been the card's content since the image builder started laying this overlay in by manifest
# (uconsole-r01-image-arch verify-image.sh re-checks every overlay file inside the built image). Without
# a capture T4 is skipped and says so.
#
# There is no T6 here any more: the check that every binary a unit runs is provided by a package
# needs a distribution's package list, so it lives in uconsole-r01-rootfs-arch. The numbers of the
# other tests are unchanged.
set -uo pipefail

repo=$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)
scratch=${UC_R01_SCRATCH:-$(dirname "$repo")/.scratch}
lab=${UC_R01_LAB_ROOTFS:-}
while [ $# -gt 0 ]; do
  case "$1" in
    --lab-rootfs) lab=${2:?}; shift 2 ;;
    -h|--help) sed -n '2,19p' "${BASH_SOURCE[0]}" | sed 's/^# \{0,1\}//'; exit 0 ;;
    *) echo "run-tests: unknown argument $1" >&2; exit 64 ;;
  esac
done

mkdir -p "$scratch"
work=$(mktemp -d "$scratch/r3-tests.XXXXXX")
trap 'rm -rf "$work"' EXIT
pass=0; fail=0; skip=0
ok()   { echo "PASS  $*"; pass=$((pass+1)); }
bad()  { echo "FAIL  $*"; fail=$((fail+1)); }
skipit(){ echo "SKIP  $*"; skip=$((skip+1)); }

manifest_entries=$work/manifest-entries
grep -v -e '^[[:space:]]*#' -e '^[[:space:]]*$' "$repo/files.sha256" > "$manifest_entries"
entries=$(wc -l < "$manifest_entries" | tr -d ' ')

# --- T1: manifest verifies, overlay installs into an empty root ----------------------------------
mkdir -p "$work/root1"
if out=$("$repo/scripts/apply-overlay.sh" "$work/root1" 2>&1); then
  got=$(find "$work/root1" \( -type f -o -type l \) | wc -l)
  if [ "$got" -eq "$entries" ]; then
    ok "T1 apply into empty root: $got/$entries manifest entries installed"
  else
    bad "T1 apply into empty root: $got installed, manifest lists $entries"; echo "$out"
  fi
else
  bad "T1 apply into empty root exited non-zero"; echo "$out"
fi

# --- T2: applying twice changes nothing ----------------------------------------------------------
before=$(cd "$work/root1" && find . \( -type f -o -type l \) -print0 | sort -z | xargs -0 -r sha256sum)
if out=$("$repo/scripts/apply-overlay.sh" "$work/root1" 2>&1); then
  after=$(cd "$work/root1" && find . \( -type f -o -type l \) -print0 | sort -z | xargs -0 -r sha256sum)
  if [ "$before" = "$after" ]; then
    ok "T2 second apply is idempotent (identical tree digest)"
  else
    bad "T2 second apply changed the tree"; diff <(echo "$before") <(echo "$after")
  fi
else
  bad "T2 second apply exited non-zero"; echo "$out"
fi

# --- T3: nothing outside the manifest is touched -------------------------------------------------
mkdir -p "$work/base/etc" "$work/base/usr/bin"
echo "unrelated" > "$work/base/etc/hostname"
echo "unrelated" > "$work/base/usr/bin/other-tool"
cp "$work/base/etc/hostname" "$work/hostname.before"
cp "$work/base/usr/bin/other-tool" "$work/other-tool.before"
if out=$("$repo/scripts/apply-overlay.sh" "$work/base" 2>&1); then
  added=$(cd "$work/base" && find . \( -type f -o -type l \) | wc -l)
  if cmp -s "$work/base/etc/hostname" "$work/hostname.before" &&
     cmp -s "$work/base/usr/bin/other-tool" "$work/other-tool.before" &&
     [ "$((added - 2))" -eq "$entries" ]; then
    ok "T3 pre-existing files untouched; exactly $entries paths added"
  else
    bad "T3 pre-existing files changed or wrong number added ($((added - 2)))"
  fi
else
  bad "T3 apply over a populated root exited non-zero"; echo "$out"
fi

# --- T4: shipped paths are byte-identical to a captured rootfs, when one is given ----------------
if [ -z "$lab" ]; then
  skipit "T4 diff vs a captured rootfs (none given: --lab-rootfs)"
elif [ -d "$lab/etc/systemd/system" ]; then
  diffs=0
  checked=0
  while read -r _sha _size _mode path; do
    case "$path" in
      overlay/*) rel=${path#overlay/}; src="$lab/$rel"; dst="$work/root1/$rel" ;;
      firmware/*) rel=${path#firmware/}; src="$lab/usr/lib/firmware/brcm/$rel"
                  dst="$work/root1/usr/lib/firmware/brcm/$rel" ;;
    esac
    if [ -L "$src" ]; then
      [ "$(readlink "$src")" = "$(readlink "$dst")" ] || { echo "  DIFF $path (link target)"; diffs=$((diffs+1)); }
      checked=$((checked+1)); continue
    fi
    [ -f "$src" ] || { echo "  DIFF $path (absent from $lab)"; diffs=$((diffs+1)); continue; }
    if ! cmp -s "$src" "$dst"; then echo "  DIFF $path"; diffs=$((diffs+1)); fi
    checked=$((checked+1))
  done < "$manifest_entries"
  if [ "$diffs" -eq 0 ] && [ "$checked" -eq "$entries" ]; then
    ok "T4 diff vs captured rootfs: $checked/$entries shipped paths identical, 0 differences"
  else
    bad "T4 diff vs captured rootfs: $diffs difference(s) over $checked path(s)"
  fi
else
  skipit "T4 diff vs captured rootfs (no rootfs at $lab)"
fi

# --- T5: a mutated file makes the installer refuse to write --------------------------------------
cp -a "$repo" "$work/repo-mut"
victim="$work/repo-mut/overlay/etc/iwd/main.conf"
python3 - "$victim" <<'PY'
import sys
p = sys.argv[1]
data = open(p, 'rb').read()
open(p, 'wb').write(data.replace(b'\n', b'\n# mutated-by-test\n', 1) if b'\n' in data else data + b'# mutated-by-test\n')
PY
if cmp -s "$victim" "$repo/overlay/etc/iwd/main.conf"; then
  bad "T5 mutation did not change the file (test is not testing anything)"
else
  mkdir -p "$work/root5"
  if out=$("$work/repo-mut/scripts/apply-overlay.sh" "$work/root5" 2>&1); then
    bad "T5 mutated file was accepted by the installer"; echo "$out"
  else
    rc=$?
    wrote=$(find "$work/root5" -mindepth 1 | wc -l)
    if [ "$rc" -eq 2 ] && [ "$wrote" -eq 0 ] && grep -q 'MANIFEST MISMATCH' <<<"$out"; then
      ok "T5 mutated file: exit 2, 'MANIFEST MISMATCH', nothing written"
    else
      bad "T5 mutated file: exit $rc, $wrote path(s) written"; echo "$out"
    fi
  fi
fi

# --- T7: device names ---------------------------------------------------------------------------
if out=$("$repo/scripts/check-device-names.sh" 2>&1); then
  ok "T7 device names: overlay/ addresses no port by a ttyUSB/ttyACM number"
else
  bad "T7 device names: overlay/ uses an enumeration-order or retired tty name"; echo "$out"
fi
mkdir -p "$work/names"
printf 'NMEA=/dev/ttyUSB3\n' > "$work/names/planted.sh"
if "$repo/scripts/check-device-names.sh" "$work/names" >/dev/null 2>&1; then
  bad "T7 device names: a planted /dev/ttyUSB3 was not caught (check is not checking anything)"
else
  ok "T7 device names: a planted /dev/ttyUSB3 is refused"
fi

# --- T8: GNSS start logic against captured modem replies -------------------------------------------
if out=$(UC_R01_TEST_TMP="$work" python3 "$repo/tests/test-gps-enable.py" 2>&1); then
  ok "T8 gps-enable: data-profile choice, SUPL server choice, settings logic, session-limit bookkeeping"
else
  bad "T8 gps-enable: logic disagrees with the captured modem replies"; echo "$out"
fi

# --- T9: the watcher renews the session across the modem's limit, once, never late -----------------
if out=$(UC_R01_TEST_TMP="$work" python3 "$repo/tests/test-gnss-watch.py" 2>&1); then
  ok "T9 gnss-watch: one restart per limit, 30 s before it is due, not repeated after a failure"
else
  bad "T9 gnss-watch: renewal timing or the seed position is wrong"; echo "$out"
fi

# --- T10: orbit-file assistance: judging and repairing a file, the QMI messages, a start's order ----
if out=$(UC_R01_TEST_TMP="$work" python3 "$repo/tests/test-assist.py" 2>&1); then
  ok "T10 assist: orbit-file checks, week repair, injection decision, QMI framing, personality round trip"
else
  bad "T10 assist: orbit-file assistance logic is wrong"; echo "$out"
fi

# --- T11: the console's Unicode map is the font's own table, and the console is told to use both --
font=$repo/overlay/usr/share/kbd/consolefonts/ter-powerline-v20b-table.psf.gz
map=$repo/overlay/usr/share/kbd/unimaps/ter-powerline-v20b.uni
if python3 "$repo/scripts/psf-table-to-uni.py" "$font" > "$work/regenerated.uni" 2>"$work/uni.err" \
   && cmp -s "$work/regenerated.uni" "$map"; then
  n=$(grep -c '^0x' "$map")
  if grep -qx "FONT=$(basename "$font")" "$repo/overlay/etc/vconsole.conf" \
     && grep -qx "FONT_UNIMAP=/usr/share/kbd/unimaps/$(basename "$map")" "$repo/overlay/etc/vconsole.conf"; then
    ok "T11 console font: the shipped map is the font's own table ($n mappings), and vconsole.conf names both"
  else
    bad "T11 console font: /etc/vconsole.conf does not name the shipped font and map"
  fi
else
  bad "T11 console font: the shipped map is not what psf-table-to-uni.py makes from the shipped font"; cat "$work/uni.err"
fi

# --- T12: the watchdog timeouts are ones the SoC's watchdog can count ------------------------------
# sunxi-wdt counts 0.5 to 16 s.  Asked for more, systemd arms nothing at all: 300 s here left the
# first clean card with no watchdog (2026-11-28).  Every RuntimeWatchdogSec/RebootWatchdogSec in
# the board's system.conf.d must be at most 16 s, or "off".
wd_bad="" wd_seen=0
while IFS= read -r line; do
  key=${line%%=*}; val=${line#*=}
  wd_seen=$((wd_seen + 1))
  case $val in
    off|0) continue ;;
    *ms) n=${val%ms}; secs=$(( n / 1000 )) ;;
    *min) n=${val%min}; secs=$(( n * 60 )) ;;
    *s) secs=${val%s} ;;
    *) secs=$val ;;
  esac
  case $secs in ''|*[!0-9]*) wd_bad="$wd_bad $key=$val(unreadable)"; continue ;; esac
  [ "$secs" -le 16 ] || wd_bad="$wd_bad $key=$val"
done < <(grep -h -E '^(RuntimeWatchdogSec|RebootWatchdogSec)=' "$repo"/overlay/etc/systemd/system.conf.d/*.conf 2>/dev/null)
if [ "$wd_seen" -gt 0 ] && [ -z "$wd_bad" ]; then
  ok "T12 watchdog: $wd_seen timeout setting(s), all within the 16 s sunxi-wdt can count"
elif [ "$wd_seen" = 0 ]; then
  bad "T12 watchdog: no RuntimeWatchdogSec in overlay/etc/systemd/system.conf.d - the board would have no watchdog"
else
  bad "T12 watchdog: beyond the 16 s the hardware can count, so systemd would arm nothing:$wd_bad"
fi

echo
echo "run-tests: $pass passed, $fail failed, $skip skipped"
[ "$fail" -eq 0 ]
