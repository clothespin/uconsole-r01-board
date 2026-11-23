# Provenance — the two shipped firmware files (D4)

`design-repos.md` §2.7 records the D4 decision as a table: two vendor blobs ship, the vendor kernel
does not. This file is the provenance half that §2.7 rule 1 requires (`firmware/PROVENANCE.md` beside
`firmware/SHA256SUMS`), so that `ls firmware/` is a complete answer to "what vendor bytes do we
ship".

## R0 state

**Neither blob is in this directory yet.** R0 created this repo; the bytes are copied in at R3.
Until then `sha256sum -c firmware/SHA256SUMS` (run from the repo root) exits 1. Observed here
2026-11-23:

```
sha256sum: firmware/brcmfmac43456-sdio.bin: No such file or directory
sha256sum: firmware/BCM4345C5.hcd: No such file or directory
sha256sum: WARNING: 2 listed files could not be read
firmware/brcmfmac43456-sdio.bin: FAILED open or read
firmware/BCM4345C5.hcd: FAILED open or read
```

That is the recorded R0 state, not a broken checksum. R3's exit criterion is that it passes.

## What ships, and where it goes

| repo path (added at R3) | size (B) | sha256 | installed to (image p4) |
|---|---|---|---|
| `firmware/brcmfmac43456-sdio.bin` | 585 884 | `7978727a783db09f44de2e87b3348adf0fa0b1c6f85ee093545f94f0e57f180f` | `/usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` |
| `firmware/BCM4345C5.hcd` | 50 981 | `62c71472c3524092d2417d6c228a597354737e34d13e075daddadd0eb9fc49bc` | `/usr/lib/firmware/BCM4345C5.hcd` |

`provision/mkrootfs.sh` installs them to those two destinations; the build fails loudly if either is
missing (D4: "rather than producing a board with no radio").

## Where they come from

Source: the **ClockworkPi stock image** (`uConsole_R01_v1.3b.img`), read from a read-only mount of
its rootfs partition, at `usr/lib/firmware/brcm/brcmfmac43456-sdio.bin` and
`usr/lib/firmware/BCM4345C5.hcd`.

Harvesting: the lab's `scripts/harvest.sh`. It copies the candidate paths out of the mounted stock
rootfs into a harvest tree — the relevant lines are

```
for f in usr/lib/firmware/ap6256/brcmfmac43456-sdio.bin \
         ... \
         usr/lib/firmware/brcm/brcmfmac43456-sdio.bin \
         usr/lib/firmware/BCM4345C5.hcd ...
```

and it reads the mount as `m4/usr/lib/firmware/...`. No download, no vendor kernel involved: these
are the two userspace blobs the stock rootfs holds, copied byte-for-byte.

### The chain, as far as it was verified here (2026-11-23)

Measured, not assumed:

- `sha256sum harvest/firmware/brcm/brcmfmac43456-sdio.bin harvest/firmware/BCM4345C5.hcd` returns the
  two hashes above — so the harvested copies and the lab `rootfs/usr/lib/firmware/...` copies
  (`sha256sum` on those returns the same two values) are the same bytes.
- The stock image's own mount (`m4/`) is **not** mounted as of this writing, so the last hop —
  harvested copy vs. the stock image's file — was not re-measured. The size-and-hash agreement
  between the two independent landings in the lab tree is what backs the row above; a re-mount and a
  third `sha256sum` is the cheap way to close it if anyone doubts it.

## What must not be copied with them (§2.7 rule 3)

- `usr/lib/firmware/ap6256/brcmfmac43456-sdio.bin` — a **different** image, 509 828 B, sha256
  `352f8579a99aac0fa4b68d344cdfd09d9ef4f78246c2ad1c7adf71950940a013` (re-measured here, and it
  returns that value). The driver loads the `brcm/` path; the `ap6256/` tree is the vendor's install
  layout. Copying both would ship a second, unverified 43456 image.
- `ap6256/BCM4345C5.hcd` — the vendor's duplicate of the same `.hcd` (identical hash), still not ours
  to add.
- The five `brcmfmac43456-sdio.*.txt` NVRAM variants (2 099 B each). Whether the two D4 files are
  sufficient without an NVRAM file is **not measured** — `design-repos.md` §6 open question 1, owned
  by the operator, blocking R3's exit criterion and the support-matrix wording.

## Size discrepancy in the lab doc

The lab's `17-wireless.md` records the `.hcd` as 55 676 B. The file is 50 981 B with the sha256 in
the table above; `design-repos.md` §2.7 rule 4 states that the checksum is authoritative and the doc's
size is wrong, and R5/PB3 corrects the doc. This repo records the measured size.

## Licence

No licence text, terms statement or redistribution note accompanies either file anywhere the audit
could read (`audit-licence.md` row 7, verdict *ship-with-notice*). D5 forbids inventing one; PB1 owns
the redistribution statement. See `../NOTICE-firmware.md`.

## Verification

```
cd <repo root>
sha256sum -c firmware/SHA256SUMS
```

Expected once R3 has copied the bytes:

```
firmware/brcmfmac43456-sdio.bin: OK
firmware/BCM4345C5.hcd: OK
```
