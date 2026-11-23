# uconsole-r01-rootfs-arch

The uConsole R-01 userspace: the overlay installed into the image's p4, the three vendor firmware
files this project ships, the package list the rest of the image is built from, and the tooling that
installs and checks them. Repo topology is `design-repos.md` §2.3/§4.3; this repo is WBS **R3**
(`16-publish-wbs.md`).

## What is in here

| path | what it is | count |
|---|---|---|
| `overlay/` | every file the image needs beyond the Arch base: systemd units, udev rules, `uconsole-r01` helpers, network/DNS/CLAT config | 91 paths |
| `firmware/` | the three D4 files, `PROVENANCE.md`, `SHA256SUMS` | 3 blobs |
| `provision/` | `packages.txt` (what the image installs) and `packages.lock` (the measured 199-package set it was captured from) | 2 files |
| `files.sha256` | manifest of every shipped path: sha256, size, mode | 94 entries |
| `scripts/` | `mkmanifest.sh` (regenerates the manifest), `apply-overlay.sh` (verifies, then installs), `check-execstart.sh` (unit → provider check) | 3 scripts |
| `tests/` | `run-tests.sh`: install into scratch roots, diff against the captured rootfs, mutate a file and prove the installer refuses | 1 script, 6 tests |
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
  Wi-Fi PSK, no LAN identifier. `overlay/` is byte-identical to the captured tree on every shipped
  path, so this is checked against a real tree, not asserted.
- **The distribution itself.** `provision.sh`/`mkrootfs.sh` (the bootstrap from the pinned base
  rootfs tarball) do not exist yet; neither does `selftest/`. `provision/packages.txt` and
  `packages.lock` are their inputs and record.
- **Redistribution rights for the firmware.** `NOTICE-firmware.md` states the facts; no licence is
  asserted over the vendor bytes (D15).
- **Two things the card has and this repo may not ship**: the vendor display-daemon binary and the
  `ap6256/` firmware copies. Both are in `docs/GAPS.md` (G1, G6).

## Commands

```
scripts/mkmanifest.sh                 # rewrite files.sha256 from the tree; --check to verify only
scripts/apply-overlay.sh <root>       # verify the manifest, then install into <root> (idempotent)
scripts/apply-overlay.sh <root> --dry-run
scripts/check-execstart.sh [--sysroot <provisioned root>]
tests/run-tests.sh [--lab-rootfs <captured rootfs>]
sha256sum -c firmware/SHA256SUMS
```

`apply-overlay.sh` verifies **every** manifest entry before writing a byte, re-verifies what it
wrote, and exits 2 on any mismatch with `MANIFEST MISMATCH` — a half-applied overlay is
indistinguishable from a broken one, so it never produces one.

## Test results (2026-11-23, this commit)

`tests/run-tests.sh` (scratch under `$UC_R01_SCRATCH`, no root, no board): **6 passed, 0 failed**.
The measured statements, verbatim:

```
PASS  T1 apply into empty root: 94/94 manifest entries installed
PASS  T2 second apply is idempotent (identical tree digest)
PASS  T3 pre-existing files untouched; exactly 94 paths added
PASS  T4 diff vs captured rootfs: 94/94 shipped paths identical, 0 differences
PASS  T5 mutated file: exit 2, 'MANIFEST MISMATCH', nothing written
PASS  T6 ExecStart check ran (gaps found — recorded in docs/GAPS.md)
```

T4 compares every shipped path (91 overlay paths + 3 firmware files) against
`$HOME/projects/uconsole-r01-arch/rootfs` with `cmp`/`readlink` and reports zero differences:
the overlay *is* what the card runs, on every path it ships. Where it is not — the dispfd binary,
the `ap6256/` copies, the missing `ssh-watch.sh` — `docs/GAPS.md` says so.

## Version (§3.4)

`2026.11.15-r01.1` — provisioning snapshot date + revision. It carries no kernel version, because
§3.3 says it has none: there is no `/lib/modules/<ver>` for the two repos to agree on, and a kernel
update must never require a rootfs rebuild.

## CI: what it proves today

Three jobs run: `lint` (forbidden tracked paths §2.6, `mkmanifest.sh --check`, `shellcheck` over
this repo's own scripts), `firmware` (exactly the three D4 files, hashes equal to both
`firmware/SHA256SUMS` and `files.sha256`) and `secrets` (no first-boot state, no password hash or
host key, no Wi-Fi credential, no LAN address or MAC, no telnet/listener rescue path in `overlay/`). `provision` and `selftest-qemu` are present but
disabled with `if: ${{ false }}`, because the provisioning script and the selftest they drive do not
exist yet — a green job must mean its stated assertion and nothing more (§5.1 rule 2, §5.6).

Green here proves: *the overlay installs and verifies, the three shipped blobs are the three
recorded bytes, and nothing secret travels in the overlay.* It does not prove the rootfs boots, and
it cannot prove Wi-Fi — QEMU has no AP6256 (§5.6).

## Licence — inherited, never invented (D5)

`LICENSE` is a pointer, not a licence: it records the inheritance and where the upstream texts live.
The firmware has its own file, `NOTICE-firmware.md`, because those bytes are the one component whose
redistribution terms are still open (PB1 owns them).
