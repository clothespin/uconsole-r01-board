# uconsole-r01-rootfs-arch

The uConsole R-01 userspace: the overlay installed into the image's p4, the provisioning recipe, the
selftest, and the only two binary files this project ships. Created in WBS **R0**
(`16-publish-wbs.md`) from the repo topology design **`design-repos.md` §4.3** — that design is the
source of every rule below.

**R0 state: skeleton.** `overlay/`, `provision/`, `selftest/`, `assets/` hold `.gitkeep` only;
`firmware/` holds its two text files (`PROVENANCE.md`, `SHA256SUMS`) and **neither blob** — the
blobs are copied at R3, and copying them is not R0's job.

## What this repo owns (§2.3)

| path | what it is |
|---|---|
| `overlay/` | the files installed into the image's p4: `etc/` (systemd units, network, uconsole-r01 knobs), `usr/` (libexec scripts) |
| `firmware/` | the two D4 files (`brcmfmac43456-sdio.bin`, `BCM4345C5.hcd`) plus `PROVENANCE.md` and `SHA256SUMS` (§2.7) |
| `provision/` | `provision.sh`, `mkrootfs.sh`, `packages.txt`, `packages.lock`, `mirrorlist.pin` |
| `selftest/` | `uconsole-selftest` (one binary, `--software`/`--hardware`/both), `checks/software/`, `checks/hardware/`, `fixtures/` |
| `assets/fonts/` | the PSF2 table font build |

## What this repo must never contain (§2.3, enforced by `lint`)

- `Image`, `vmlinux`, any DTB, or `/lib/modules` — the kernel comes from the kernel package, and D13
  means there is no module tree to carry. `lint` fails on `lib/modules/`.
- A `boot.scr`, a partition table, the vendor kernel, or any binary file other than the two in §2.7.
- First-boot secrets: `/etc/shadow` with a hash, `/etc/machine-id`, `ssh_host_*`, Wi-Fi/iwd
  credentials, any PSK.
- LAN identifiers: host Wi-Fi `192.168.1.5`, board addresses, the board's wlan MAC.
- A telnet or other unauthenticated rescue path (PLAN §5.4, lab trap #98).
- Lab-only path citations.
- Anything on the cross-cutting forbidden list (§2.6), identical in all five repos.

## Layout (§4.3, depth 2)

```
overlay/    etc/ (systemd units, network, uconsole-r01 knobs), usr/ (libexec scripts)
firmware/   brcmfmac43456-sdio.bin, BCM4345C5.hcd, PROVENANCE.md, SHA256SUMS
provision/  provision.sh, mkrootfs.sh, packages.txt, packages.lock, mirrorlist.pin
selftest/   uconsole-selftest, checks/ (software/, hardware/), fixtures/
assets/     fonts/ (PSF2 + unimap build)
ci/         lint.sh, provision-in-container.sh, qemu-selftest.sh
```

`selftest/checks/` splits by what it can prove where: `software/` runs in QEMU (units
enabled/disabled, no listener on 23/2323, no `/lib/modules`, 4G target disabled, no idle-suspend
policy); `hardware/` needs the board (panel, keys, trackball, Wi-Fi, BT, battery). One binary, two
modes, because different CI jobs and the support matrix cite different modes (§4.3).

## Version (§3.4)

`2026.11.15-r01.1` — provisioning snapshot date + revision. It carries **no kernel version**, because
§3.3 says it has none: there is no `/lib/modules/<ver>` for the two repos to agree on, and a kernel
update must never require a rootfs rebuild.

## CI: what it proves today

`ci.yml` runs exactly one job with a body, `lint`: it fails on any tracked path matching §2.6.

`firmware`, `secrets`, `provision`, `selftest-qemu` and `lint-release` (§5.2) are present as
**disabled** jobs (`if: ${{ false }}`) with the work named in a TODO; enabling them is R3. They are
disabled rather than stubbed-green because a green run must mean the job's stated assertion and
nothing more (§5.1 rule 2, §5.6) — and today the `firmware` job would fail by definition, since the
two blobs are not in the tree yet.

When R3 finishes, a green run will prove: *the overlay is syntactically valid, the two shipped blobs
are the two recorded bytes, no secret is present, and a rootfs built from the pinned inputs boots in
QEMU and passes the software selftest.* It will not prove Wi-Fi — QEMU has no AP6256 (§5.6).

## Licence — inherited, never invented (D5)

`LICENSE` is a pointer, not a licence: it records the inheritance and where the upstream texts live.
Firmware has its own file, `NOTICE-firmware.md`, because the two blobs are the one component whose
redistribution terms are still open (PB1 owns them).
