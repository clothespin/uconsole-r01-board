# Provenance — the three shipped firmware files (D4)

`design-repos.md` §2.7 fixes D4 as "the vendor blobs ship, the vendor kernel does not", and WBS
row R3 names the three files. This is the provenance half §2.7 rule 1 requires beside
`firmware/SHA256SUMS`, so that `ls firmware/` is a complete answer to "what vendor bytes does this
repo ship".

Every hash and size below was measured with `sha256sum` / `stat` in the lab tree
(`$HOME/projects/uconsole-r01-arch/rootfs`, target R3, 2026-11-23) and re-measured in this
repo after copying (`sha256sum *` in `firmware/`, identical values; `sha256sum -c SHA256SUMS` → 3× OK).

## What ships, and where it goes

| repo path | size (B) | sha256 | installed to (image p4) |
|---|---|---|---|
| `firmware/brcmfmac43456-sdio.bin` | 585 884 | `7978727a783db09f44de2e87b3348adf0fa0b1c6f85ee093545f94f0e57f180f` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` |
| `firmware/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | 2 099 | `66c71eb53b47c49d42386b66735134578640b0946f3f46e44f384fef5aacfd9e` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` |
| `firmware/BCM4345C5.hcd` | 55 676 | `fb9f4ec2df5301bd35f416384e103c012c5983024c49aa72fbbaf90177512caa` | `/usr/lib/firmware/brcm/BCM4345C5.hcd` |

`scripts/apply-overlay.sh` installs them to the third column, and `files.sha256` carries the same
three hashes, so a build that loses one fails the manifest check before anything is written.

## Where each file comes from

**`brcmfmac43456-sdio.bin`** — the ClockworkPi stock image (`uConsole_R01_v1.3b.img`), read from a
read-only mount of its rootfs partition at `usr/lib/firmware/brcm/brcmfmac43456-sdio.bin`, harvested
by the lab's `scripts/harvest.sh`. It is the only 43456 image the driver can be made to ask for on
this board: the DT's `/compatible[0]` is `clockwork,r-01-uconsole`, and `brcmfmac` builds
`brcm/brcmfmac43456-sdio.bin` from the chip id, so the filename carries no board suffix.

**`brcmfmac43456-sdio.clockwork,r-01-uconsole.txt`** — vendor image bytes under the *only* NVRAM
name this device tree can produce. With `brcm,board-type` absent from the wifi node, `brcmfmac`
takes string 0 of `/compatible` as the board type and requests
`brcmfmac43456-sdio.<board>.txt`; the name in this repo is that derivation, not a choice. Without
it the image loads and `wlan0` never appears (`evidence/nvram/README.md` in the lab tree).

**`BCM4345C5.hcd`** — 55 676 B, the patch version the kernel actually loads
(`[Version: 1052.1108]`). This is *not* the file the harvest list originally carried: the 50 981 B
copy at `usr/lib/firmware/BCM4345C5.hcd` and `usr/lib/firmware/ap6256/BCM4345C5.hcd` matches no
name `btbcm_initialize()` can request (`brcm/<name>.hcd` from lmp_subver `0x6606` plus
`/compatible[0]`), and was never loaded. `design-repos.md` §2.7 rule 4 records that resolution and
those two copies are gone from the lab tree; `docs/17-wireless.md`'s 55 676 B is the correct size.
The R0 version of this file listed the 50 981 B/`62c71472…` values at
`/usr/lib/firmware/BCM4345C5.hcd`; that was the pre-resolution state, and it is wrong for the file
that ships.

## Licence position (D5, D15)

The three files are Broadcom/Cypress firmware images. **No licence file, terms statement or
redistribution permission accompanies any of them** anywhere the audit could read
(`audit-licence.md` row 7, verdict *ship-with-notice*; `docs/NOTICE-image.md` §3). This repo asserts
no licence over them and makes no compliance claim on anyone's behalf (D15): it records what the
bytes are, where they came from and what their checksums are. `../NOTICE-firmware.md` is the
shipped notice; PB1 owns the redistribution statement, and `TAKEDOWN.md` in the lab tree is the
removal procedure.

The vendor *userspace* binaries are a different case and are **not** shipped — `audit-licence.md`
row 18 puts them at do-not-ship, and `design-repos.md` §2.3 forbids any binary in this repo other
than the firmware files. That decision has a cost, recorded in `../docs/GAPS.md` (G1): the display
daemon unit ships here, its binary does not.

## What is deliberately not here

- `ap6256/brcmfmac43456-sdio.bin` — a **different** image (509 828 B, sha256
  `352f8579a99aac0fa4b68d344cdfd09d9ef4f78246c2ad1c7adf71950940a013`) that sits in the vendor's
  install layout; `brcmfmac` never requests an `ap6256/` name. The lab's `scripts/overlay_rootfs.sh`
  still copies it — see `../docs/GAPS.md` (G6).
- `ap6256/nvram_ap6256.txt` and the five further `brcmfmac43456-sdio.*.txt` NVRAM variants present
  in the vendor tree: unreachable names, so unreachable bytes.
- The vendor kernel, its DTBs and the bootloader region: D3/D4, and `ci` `lint` fails on them.

## Verification

```
cd <repo root>
sha256sum -c firmware/SHA256SUMS          # 3 lines, all OK
scripts/mkmanifest.sh --check             # the same hashes, as deployed
```
