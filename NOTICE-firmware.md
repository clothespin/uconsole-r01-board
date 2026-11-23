# Notice — the three shipped firmware files (D4, D5)

This project ships **exactly three** binary files, all in `firmware/`:

| file | destination in the image |
|---|---|
| `firmware/brcmfmac43456-sdio.bin` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` |
| `firmware/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` |
| `firmware/BCM4345C5.hcd` | `/usr/lib/firmware/brcm/BCM4345C5.hcd` |

They ship because Arch's `linux-firmware-broadcom` contains neither the 43456 image nor the patch
(NVRAM) the board's device tree derives, and without them there is no `wlan0` and no Bluetooth (D4,
`docs/17-wireless.md`, `evidence/nvram/README.md` in the lab tree). D4's rationale is that the
package simply does not contain what the chip asks for.

## Licence status — open, and named as open

The vendor material carries **no licence text, terms statement or redistribution note** anywhere the
audit could read (`audit-licence.md` row 7: "checksums only"; verdict *ship-with-notice*). D4 decided
these files ship; D5 requires the inheritance to be documented and the upstream text to travel.
Neither is satisfied yet for these bytes, and inventing a licence for them is exactly what D5
forbids (D15: record facts, assert no right).

Owner: **PB1** ("secrets scan + scrub, provenance pages, licence texts"). Until PB1 lands, treat
`firmware/` as the one place in this repo whose redistribution terms are unresolved. Removal
procedure: `TAKEDOWN.md` in the lab tree — an image built without these files has no radio, and
nothing else changes.

## What is deliberately *not* here

- The vendor's `ap6256/` copies of the same names. `ap6256/brcmfmac43456-sdio.bin` is a **different
  image** (509 828 B, sha256 `352f8579…40a013`) and the driver loads the `brcm/` path; shipping both
  would add a second, unverified 43456 image (§2.7 rule 3).
- The five further NVRAM variants beside the vendor's `brcm/` image, and `nvram_ap6256.txt`: names
  this device tree cannot produce, so bytes nothing can load.
- The vendor kernel, its DTBs and its bootloader region: D3/D4, and `ci` `lint` fails on them.
- The vendor *userspace* binaries (`r01-dispfd-daemon.elf`, `cpi-backlight`): `audit-licence.md`
  row 18, do-not-ship. See `docs/GAPS.md` G1 for what that leaves broken.
