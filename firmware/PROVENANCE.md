# Provenance - the three shipped firmware files

The vendor bytes this repository ships, where each came from and why each has the name it has. The
license texts that travel with them, and a short `WHENCE`, are installed beside the console font's in
`overlay/usr/share/licenses/uconsole-r01-board/`.

## What ships, and where it goes

| repo path | size (B) | sha256 | installed to (image p4) |
|---|---|---|---|
| `firmware/brcmfmac43456-sdio.bin` | 585 884 | `7978727a783db09f44de2e87b3348adf0fa0b1c6f85ee093545f94f0e57f180f` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` |
| `firmware/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | 2 099 | `66c71eb53b47c49d42386b66735134578640b0946f3f46e44f384fef5aacfd9e` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` |
| `firmware/BCM4345C5.hcd` | 55 676 | `fb9f4ec2df5301bd35f416384e103c012c5983024c49aa72fbbaf90177512caa` | `/usr/lib/firmware/brcm/BCM4345C5.hcd` |

`scripts/apply-overlay.sh` installs them to the last column, and `files.sha256` carries the same three
hashes, so a build that loses one fails the manifest check before anything is written. The hashes were
measured in the lab on 2026-11-23 and again in this repository after copying (`sha256sum -c SHA256SUMS`:
3 OK).

## Where each file comes from

**`brcmfmac43456-sdio.bin`** - ClockworkPi's stock image (`uConsole_R01_v1.3b.img`), read from a read-only
mount of its root partition at `usr/lib/firmware/brcm/brcmfmac43456-sdio.bin`. It is ClockworkPi's own
build: its git blob (`61fd45797c77`) is in none of linux-firmware, Raspberry Pi's firmware-nonfree
(bookworm, trixie), armbian/firmware or LibreELEC's firmware repositories (compared 2026-11-28). It is the
only 43456 image the driver can be made to ask for on this board: the device tree's `/compatible[0]` is
`clockwork,r-01-uconsole`, and `brcmfmac` builds `brcm/brcmfmac43456-sdio.bin` from the chip id, so the
file name carries no board suffix.

**`brcmfmac43456-sdio.clockwork,r-01-uconsole.txt`** - the NVRAM file: the vendor image's bytes under the
*only* NVRAM name this device tree can produce. With `brcm,board-type` absent from the Wi-Fi node,
`brcmfmac` takes string 0 of `/compatible` as the board type and requests `brcmfmac43456-sdio.<board>.txt`;
the name here is that derivation, not a choice. Without it the firmware loads and `wlan0` never appears
(measured in the lab).

**`BCM4345C5.hcd`** - the Bluetooth patch the kernel actually loads (`[Version: 1052.1108]`),
byte-identical to Raspberry Pi's: `debian/firmware/broadcom/BCM4345C5.hcd` in
https://github.com/RPi-Distro/bluez-firmware (branches `pios/trixie` and `bookworm`, git blob
`762359d31ddb`). It is *not* the 50 981-byte copy the vendor image carries at
`usr/lib/firmware/BCM4345C5.hcd` and `usr/lib/firmware/ap6256/BCM4345C5.hcd`: no name
`btbcm_initialize()` can request (`brcm/<name>.hcd`, from lmp_subver `0x6606` plus `/compatible[0]`)
reaches that copy, so it was never loaded.

## Terms

The texts are in `overlay/usr/share/licenses/uconsole-r01-board/`, installed with the files; `WHENCE` there
says which covers which. This follows what distributions that ship this chip's firmware do - the vendor's
text travels with the binary:

| file | license text | basis |
|---|---|---|
| `BCM4345C5.hcd` | `LICENCE.cypress` | Raspberry Pi and Debian ship this exact file with it |
| `brcmfmac43456-sdio.bin` | `LICENCE.broadcom_bcm43xx` | the text linux-firmware ships Broadcom's brcmfmac firmware under, and NetBSD beside its 43456 image; this build came with no license of its own, and Raspberry Pi labels its own 43456 builds with Synaptics' terms |
| `brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | none | no license stated by its source; linux-firmware carries most board NVRAM files under GPLv2, when the board's maker submits them |

Both license texts are verbatim from linux-firmware.git `LICENSES/` at `66a9a75560fc`. This repository
asserts no license over the three files beyond shipping those texts with them. `../NOTICE-firmware.md` is
the removal procedure.

The vendor *userspace* binaries are a different case and are **not** shipped: their terms are unknown and
nothing here needs them: the unit that started the vendor display daemon left the overlay as well, in
`a0a4b96` (`../docs/GAPS.md`, G1).

## What is deliberately not here

- `ap6256/brcmfmac43456-sdio.bin` - a **different** image (509 828 B, sha256
  `352f8579a99aac0fa4b68d344cdfd09d9ef4f78246c2ad1c7adf71950940a013`) that sits in the vendor's install
  layout; `brcmfmac` never requests an `ap6256/` name. See `../docs/GAPS.md` (G6).
- `ap6256/nvram_ap6256.txt` and the five further `brcmfmac43456-sdio.*.txt` NVRAM variants in the vendor
  tree: names this device tree cannot produce, so bytes nothing can load.
- The vendor kernel, its device trees and the boot region: `ci` `lint` fails on them.

## Verification

```
cd <repo root>
sha256sum -c firmware/SHA256SUMS          # 3 lines, all OK
scripts/mkmanifest.sh --check             # the same hashes, as deployed
```
