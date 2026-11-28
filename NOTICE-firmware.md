# Notice - the three shipped firmware files

This repository ships **exactly three** vendor binaries. All of them are in `firmware/`:

| file | destination in the image | license text shipped with it |
|---|---|---|
| `firmware/brcmfmac43456-sdio.bin` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` | `LICENCE.broadcom_bcm43xx` |
| `firmware/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | none stated by its source |
| `firmware/BCM4345C5.hcd` | `/usr/lib/firmware/brcm/BCM4345C5.hcd` | `LICENCE.cypress` |

They ship because Arch's `linux-firmware-broadcom` contains neither the 43456 image nor the NVRAM
file the board's device tree asks for, and without them there is no `wlan0` and no Bluetooth.

The license texts and a `WHENCE` (where each file came from, which text covers it and why) are in
`overlay/usr/share/licenses/uconsole-r01-board/`, so they are installed with the files;
`firmware/PROVENANCE.md` has the detail. The kernel package of `uconsole-r01-kernel-arch` builds
the same three files into the kernel and ships the same texts.

## If a rights holder objects

1. `git rm` the file named, drop its line from `firmware/SHA256SUMS`, run `scripts/mkmanifest.sh`
   and commit; the root filesystem and image repositories then pin the new manifest.
2. Delete the published card images that contain it. The kernel package embeds the same files:
   follow `uconsole-r01-kernel-arch`'s `NOTICE.md` as well.
3. Without the Wi-Fi files there is no `wlan0`; without the `.hcd`, no Bluetooth. Nothing else
   changes.
4. Reply saying exactly what was removed, from which repositories and releases. Do not argue the
   position.

## What is deliberately *not* here

- The vendor's `ap6256/` copies of the same names. `ap6256/brcmfmac43456-sdio.bin` is a *different*
  image (509 828 B, sha256 `352f8579…40a013`) and the driver loads the `brcm/` path; shipping both
  would add a second, unverified 43456 image.
- The five further NVRAM variants beside the vendor's `brcm/` image, and `nvram_ap6256.txt`: names
  this device tree cannot produce, so bytes nothing can load.
- The vendor kernel, its device trees and its boot region: `ci` `lint` fails on them.
- The vendor *userspace* binaries (`r01-dispfd-daemon.elf`, `cpi-backlight`): their terms are
  unknown, and nothing here starts them: the display daemon's unit left the overlay too
  (`docs/GAPS.md`, G1).
