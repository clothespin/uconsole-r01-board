# uconsole-r01-board

Board support for the uConsole R-01's userspace: the files a root filesystem needs beyond its
distribution's base - systemd units, udev rules, the `uconsole-r01` helpers, network configuration -
and the three vendor firmware files this project ships, with the tooling that installs and checks
them.

Nothing in here is about one distribution. Each distribution's root filesystem repository
(`uconsole-r01-rootfs-arch` today) consumes this one at a pin and adds its own package list and
provisioner, the way each kernel packaging repository consumes the patch series.

## What is in here

| path | what it is | count |
|---|---|---|
| `overlay/` | every file the image needs beyond the distribution's base: systemd units, udev rules, `uconsole-r01` helpers, network/DNS config, the console font, the third-party license texts | 96 paths |
| `firmware/` | the three vendor files, `PROVENANCE.md`, `SHA256SUMS` | 3 blobs |
| `files.sha256` | manifest of every shipped path: sha256, size, mode | 99 entries |
| `scripts/` | `mkmanifest.sh` (regenerates the manifest), `apply-overlay.sh` (verifies, then installs), `check-device-names.sh` (no port addressed by a kernel tty name), `psf-table-to-uni.py` (makes the console's Unicode map from the font file) | 4 scripts |
| `tests/` | `run-tests.sh`: install into scratch roots, mutate a file and prove the installer refuses, the device-name check, and offline checks of the GNSS scripts (`test-gps-enable.py`, `test-gnss-watch.py`, `test-assist.py`) | 1 runner, 3 test files |
| `docs/GAPS.md` | what this repository does **not** reproduce, measured and reported rather than guessed | - |

`overlay/` maps to `<root>/`, `firmware/` to `<root>/usr/lib/firmware/brcm/`. Nothing else is
installed: the manifest names every path, and the installer writes nothing that is not in it.

## What this repository is *not* responsible for

- **The kernel.** No `Image`, no DTB, no `/lib/modules`: the kernel package owns those. `ci`
  `lint` fails on `lib/modules/`.
- **The boot chain.** No `boot.scr`, no partition table, no bootloader region: that is
  `uconsole-r01-image-arch`.
- **The distribution.** Which packages are installed, how the root filesystem is bootstrapped,
  which accounts exist: that is `uconsole-r01-rootfs-<distro>`. The units here are systemd units; a
  distribution without systemd needs its own.
- **Unit enablement.** Which units are enabled is the provisioner's decision, not a file
  permission. Two enablement symlinks happen to travel in the overlay (they were in the captured
  tree - see `docs/GAPS.md` G7) but no script here runs `systemctl`.
- **First-boot state and secrets.** No `/etc/machine-id`, no `shadow` hash, no `ssh_host_*`, no Wi-Fi
  PSK, no LAN identifier: the `secrets` CI job scans `overlay/` for each of them.
- **Redistribution rights for the firmware.** `NOTICE-firmware.md` states the facts; no license is
  asserted over the vendor bytes.
- **One thing the card has and this repository may not ship**: the vendor's `ap6256/` firmware
  copies (`docs/GAPS.md` G6).

## GNSS assistance: what leaves the device, and what is kept on it

The 4G stack is off until `r01-4g-on`; nothing below happens before that.

| what | where it goes | to switch it off |
|---|---|---|
| The modem asks an assistance (SUPL) server for satellite data at each GNSS session, over its own cellular data. The request tells that server which cell the modem is on. Default server: `supl.google.com` | Google | `GPS_SUPL_HOST=` (empty) |
| A predicted-orbit file is downloaded over plain HTTP, at most once a day while the stack runs, and injected at the next start. The request carries no position | Qualcomm (`xtrapath*.izatcloud.net`) | `GPS_XTRA=0` |
| The place of the last fix, rounded to a tenth of a degree (about 10 km), is kept in `/var/lib/uconsole-r01/gnss-seed` (root only) and given to the engine at a start, which then searches deep at once | stays on the device | `GPS_SEED=0` |

Settings are `NAME=value` lines in `/etc/uconsole-r01/gnss.conf`, which this repo does not ship and the
GNSS units read if it exists. The measurements behind each of these are in the heads of
`4g-gps-enable.py` (SUPL, the modem's 3000 s session limit) and `4g-assist.py` (the orbit file, the
seed, the detour through the modem's QMI personality).

## Commands

```
scripts/mkmanifest.sh                 # rewrite files.sha256 from the tree; --check to verify only
scripts/apply-overlay.sh <root>       # verify the manifest, then install into <root> (idempotent)
scripts/apply-overlay.sh <root> --dry-run
tests/run-tests.sh [--lab-rootfs <captured rootfs>]
sha256sum -c firmware/SHA256SUMS
```

`apply-overlay.sh` verifies **every** manifest entry before writing a byte, re-verifies what it wrote,
and exits 2 on any mismatch with `MANIFEST MISMATCH` - a half-applied overlay is indistinguishable from
a broken one, so it never produces one.

## How it is consumed

A consumer pins two things: the commit, and the sha256 of `files.sha256`, which changes whenever a
shipped byte or mode does. On 2026-11-28 that hash is
`357420c6b2ea7a3418e8254e9d3dc097e5ed4f4200acc68f52c069f753439ab4`. Releases will be `board-vN` tags;
none exists yet.

## Test results (2026-11-28)

`tests/run-tests.sh` (no root, no board; scratch under `$UC_R01_SCRATCH`): **11 passed, 0 failed, 1
skipped.** The measured statements, verbatim:

```
PASS  T1 apply into empty root: 99/99 manifest entries installed
PASS  T2 second apply is idempotent (identical tree digest)
PASS  T3 pre-existing files untouched; exactly 99 paths added
SKIP  T4 diff vs a captured rootfs (none given: --lab-rootfs)
PASS  T5 mutated file: exit 2, 'MANIFEST MISMATCH', nothing written
PASS  T7 device names: overlay/ addresses no port by a ttyUSB/ttyACM number
PASS  T7 device names: a planted /dev/ttyUSB3 is refused
PASS  T8 gps-enable: data-profile choice, SUPL server choice, settings logic, session-limit bookkeeping
PASS  T9 gnss-watch: one restart per limit, 30 s before it is due, not repeated after a failure
PASS  T10 assist: orbit-file checks, week repair, injection decision, QMI framing, personality round trip
PASS  T11 console font: the shipped map is the font's own table (623 mappings), and vconsole.conf names both
PASS  T12 watchdog: 2 timeout setting(s), all within the 16 s sunxi-wdt can count
```

There is no T6: the check that every binary a unit runs is provided by a package needs a
distribution's package list and moved to `uconsole-r01-rootfs-arch` with it.

T4 used to compare every shipped path with the rootfs captured off the lab card and reported 94/94
identical on 2026-11-23. That capture stopped being what the card runs when the image builder began
laying this overlay in by manifest, so the comparison now needs a capture to be named and is skipped
without one. What stands in for it: `uconsole-r01-image-arch`'s `verify-image.sh` re-checks every overlay
file inside the built image by sha256, size and mode; and on 2026-11-27 the 89 overlay paths were
hashed on the running card against this manifest - 87 identical, `/etc/fstab` different and
`system.conf.d/10-watchdog.conf` absent (a card built before both).

## CI: what it proves today

Four jobs run: `lint` (forbidden tracked paths, `mkmanifest.sh --check`, `shellcheck` over this
repository's own scripts), `tests` (`tests/run-tests.sh`), `firmware` (exactly the three vendor files,
hashes equal to both `firmware/SHA256SUMS` and `files.sha256`) and `secrets` (no first-boot state, no
password hash or host key, no Wi-Fi credential, no LAN address or MAC, no telnet/listener rescue path in
`overlay/`).

Green here proves: *the overlay installs and verifies, no script addresses a port by a kernel tty name,
the GNSS scripts decide as their tests say, the three shipped blobs are the three recorded bytes, and
nothing secret travels in the overlay.* It does not prove that a root filesystem built with these files
boots; that is each distribution repository's job, and none can prove Wi-Fi - QEMU has no AP6256.

## History

Until 2026-11-27 this repository was named `uconsole-r01-rootfs-arch` and also held the Arch package
lists. Commit subjects and file contents from before that date use the old name.

## License

MIT (`LICENSE`) for the files this project wrote. Third-party files keep their own terms: `NOTICE.md`
lists them, and the firmware has its own file, `NOTICE-firmware.md`, because no terms for those bytes are
recorded anywhere.
