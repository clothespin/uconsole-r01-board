# Notice — the two shipped firmware files (D4, D5)

This project ships **exactly two** binary files, both in `firmware/`:

| file | destination in the image |
|---|---|
| `firmware/brcmfmac43456-sdio.bin` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` |
| `firmware/BCM4345C5.hcd` | `/usr/lib/firmware/BCM4345C5.hcd` |

They ship because Arch's `linux-firmware-broadcom` contains neither, and the upstream 43455 image
loads but leaves no `wlan0` (D4, and the measurement recorded in the lab's `17-wireless.md`). D4's
rationale is that the package simply does not contain what the chip asks for.

## Licence status — open, and named as open

The vendor material carries **no licence text, terms statement or redistribution note** anywhere the
audit could read (`audit-licence.md` row 7: "checksums only"; verdict *ship-with-notice*). D4 decided
these two files ship; D5 requires the inheritance to be documented and the upstream text to travel.
Neither is satisfied yet for these bytes, and inventing a licence for them is exactly what D5
forbids.

Owner: **PB1** ("secrets scan + scrub, provenance pages, licence texts"). Until PB1 lands, treat the
`firmware/` directory as the one place in this repo whose redistribution terms are unresolved.

## What is deliberately *not* here

- The vendor's `ap6256/` copies of the same names. `ap6256/brcmfmac43456-sdio.bin` is a **different
  image** (509 828 B, sha256 `352f8579…40a013`) and the driver loads the `brcm/` path; shipping both
  would add a second, unverified 43456 image (§2.7 rule 3).
- The five NVRAM variants beside the `brcm/` image in the vendor tree. Whether the two D4 files are
  *sufficient* without NVRAM has not been measured — that is open question 1 in `design-repos.md` §6
  and it blocks R3's exit criterion, not this file.
- The vendor kernel, its DTBs and its bootloader: D3/D4, and `lint` fails on them anyway (§2.6).
