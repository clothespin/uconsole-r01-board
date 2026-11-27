# uconsole-r01-rootfs-arch

The uConsole R-01 userspace: the overlay installed into the image's p4, the three vendor firmware
files this project ships, the package list the rest of the image is built from, and the tooling that
installs and checks them. Repo topology is `design-repos.md` §2.3/§4.3; this repo is WBS **R3**
(`16-publish-wbs.md`).

## What is in here

| path | what it is | count |
|---|---|---|
| `overlay/` | every file the image needs beyond the Arch base: systemd units, udev rules, `uconsole-r01` helpers, network/DNS config | 91 paths |
| `firmware/` | the three D4 files, `PROVENANCE.md`, `SHA256SUMS` | 3 blobs |
| `provision/` | `packages.txt` (what the image installs) and `packages.lock` (the measured 199-package set it was captured from) | 2 files |
| `files.sha256` | manifest of every shipped path: sha256, size, mode | 94 entries |
| `scripts/` | `mkmanifest.sh` (regenerates the manifest), `apply-overlay.sh` (verifies, then installs), `check-execstart.sh` (unit → provider check), `check-device-names.sh` (no port addressed by a kernel tty name) | 4 scripts |
| `tests/` | `run-tests.sh` (T1–T10): install into scratch roots, mutate a file and prove the installer refuses, the device-name check, and offline checks of the GNSS scripts (`test-gps-enable.py`, `test-gnss-watch.py`, `test-assist.py`) | 1 runner, 3 test files |
| `docs/GAPS.md` | what this repo does **not** reproduce, measured and reported rather than guessed | — |

`overlay/` maps to `<root>/`, `firmware/` to `<root>/usr/lib/firmware/brcm/`. Nothing else is
installed: the manifest names every path, and the installer writes nothing that is not in it.

## What this repo is *not* responsible for

- **The kernel.** No `Image`, no DTB, no `/lib/modules` — the kernel package owns those, and D13
  means there is no module tree to carry. `ci` `lint` fails on `lib/modules/`.
- **The boot chain.** No `boot.scr`, no partition table, no bootloader region: that is
  `uconsole-r01-image`.
- **Unit enablement.** Which units are `systemctl enable`d is provisioning's decision, not a file
  permission. Two enablement symlinks happen to travel in the overlay (they were in the captured
  tree — see `docs/GAPS.md` G7) but no script here runs `systemctl`.
- **First-boot state and secrets.** No `/etc/machine-id`, no `shadow` hash, no `ssh_host_*`, no
  Wi-Fi PSK, no LAN identifier: the `secrets` CI job scans `overlay/` for each of them.
- **The distribution itself.** `provision.sh`/`mkrootfs.sh` (the bootstrap from the pinned base
  rootfs tarball) do not exist yet; neither does `selftest/`. `provision/packages.txt` and
  `packages.lock` are their inputs and record.
- **Redistribution rights for the firmware.** `NOTICE-firmware.md` states the facts; no licence is
  asserted over the vendor bytes (D15).
- **One thing the card has and this repo may not ship**: the vendor's `ap6256/` firmware copies
  (`docs/GAPS.md` G6).

## GNSS assistance: what leaves the device, and what is kept on it

The 4G stack is off until `r01-4g-on`; nothing below happens before that.

| what | where it goes | to switch it off |
|---|---|---|
| The modem asks an assistance (SUPL) server for satellite data at each GNSS session, over its own cellular data. The request tells that server which cell the modem is on. Default server: `supl.google.com` | Google | `GPS_SUPL_HOST=` (empty) |
| A predicted-orbit file is downloaded over plain HTTP, at most once a day while the stack runs, and injected at the next start. The request carries no position | Qualcomm (`xtrapath*.izatcloud.net`) | `GPS_XTRA=0` |
| The place of the last fix, rounded to a tenth of a degree (about 10 km), is kept in `/var/lib/uconsole-r01/gnss-seed` (root only) and given to the engine at a start, which then searches deep at once | stays on the device | `GPS_SEED=0` |

Settings are `NAME=value` lines in `/etc/uconsole-r01/gnss.conf`, which this repo does not ship and
the GNSS units read if it exists. The measurements behind each of these are in the heads of
`4g-gps-enable.py` (SUPL, the modem's 3000 s session limit) and `4g-assist.py` (the orbit file, the
seed, the detour through the modem's QMI personality).

## Commands

```
scripts/mkmanifest.sh                 # rewrite files.sha256 from the tree; --check to verify only
scripts/apply-overlay.sh <root>       # verify the manifest, then install into <root> (idempotent)
scripts/apply-overlay.sh <root> --dry-run
scripts/check-execstart.sh [--sysroot <provisioned root>]
tests/run-tests.sh [--lab-rootfs <captured rootfs>] [--provisioned-rootfs <rootfs with a pacman db>]
sha256sum -c firmware/SHA256SUMS
```

`apply-overlay.sh` verifies **every** manifest entry before writing a byte, re-verifies what it
wrote, and exits 2 on any mismatch with `MANIFEST MISMATCH` — a half-applied overlay is
indistinguishable from a broken one, so it never produces one.

## Test results (2026-11-27)

`tests/run-tests.sh` (no root, no board; scratch under `$UC_R01_SCRATCH`): **10 passed, 0 failed,
1 skipped**. The measured statements, verbatim:

```
PASS  T1 apply into empty root: 94/94 manifest entries installed
PASS  T2 second apply is idempotent (identical tree digest)
PASS  T3 pre-existing files untouched; exactly 94 paths added
SKIP  T4 diff vs a captured rootfs (none given: --lab-rootfs)
PASS  T5 mutated file: exit 2, 'MANIFEST MISMATCH', nothing written
PASS  T6 ExecStart check ran (gaps found — recorded in docs/GAPS.md):
PASS  T7 device names: overlay/ addresses no port by a ttyUSB/ttyACM number
PASS  T7 device names: a planted /dev/ttyUSB3 is refused
PASS  T8 gps-enable: data-profile choice, SUPL server choice, settings logic, session-limit bookkeeping
PASS  T9 gnss-watch: one restart per limit, 30 s before it is due, not repeated after a failure
PASS  T10 assist: orbit-file checks, week repair, injection decision, QMI framing, personality round trip
```

T4 used to compare every shipped path with the rootfs captured off the lab card and reported
94/94 identical on 2026-11-23. That capture stopped being what the card runs when the image
builder began laying this overlay in by manifest, so the comparison now needs a capture to be
named and is skipped without one. What stands in for it: `uconsole-r01-image`'s `verify-image.sh`
re-checks every overlay file inside the built image by sha256, size and mode; and on 2026-11-27
the 89 overlay paths were hashed on the running card against this manifest - 87 identical,
`/etc/fstab` different and `system.conf.d/10-watchdog.conf` absent (a card built before both).

T6 and T4 need trees a CI runner does not have; there the run is 9 passed, 2 skipped.

## Version (§3.4)

`2026.11.15-r01.1` — provisioning snapshot date + revision. It carries no kernel version, because
§3.3 says it has none: there is no `/lib/modules/<ver>` for the two repos to agree on, and a kernel
update must never require a rootfs rebuild.

## CI: what it proves today

Four jobs run: `lint` (forbidden tracked paths §2.6, `mkmanifest.sh --check`, `shellcheck` over
this repo's own scripts), `tests` (`tests/run-tests.sh`), `firmware` (exactly the three D4 files, hashes equal to both
`firmware/SHA256SUMS` and `files.sha256`) and `secrets` (no first-boot state, no password hash or
host key, no Wi-Fi credential, no LAN address or MAC, no telnet/listener rescue path in `overlay/`). `provision` and `selftest-qemu` are present but
disabled with `if: ${{ false }}`, because the provisioning script and the selftest they drive do not
exist yet — a green job must mean its stated assertion and nothing more (§5.1 rule 2, §5.6).

Green here proves: *the overlay installs and verifies, no script addresses a port by a kernel tty
name, the GNSS scripts decide as their tests say, the three shipped blobs are the three recorded
bytes, and nothing secret travels in the overlay.* It does not prove the rootfs boots, and
it cannot prove Wi-Fi — QEMU has no AP6256 (§5.6).

## Licence — inherited, never invented (D5)

`LICENSE` is a pointer, not a licence: it records the inheritance and where the upstream texts live.
The firmware has its own file, `NOTICE-firmware.md`, because those bytes are the one component whose
redistribution terms are still open (PB1 owns them).
