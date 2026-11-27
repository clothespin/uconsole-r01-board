# Third-party files in this repository

`LICENSE` (MIT) covers the files this project wrote: everything under `overlay/` that is not
listed below, `scripts/`, `tests/`, `selftest/`, `ci/` and the documentation.

| what | comes from | terms | where the upstream text lives |
|---|---|---|---|
| `firmware/brcmfmac43456-sdio.bin`, `firmware/BCM4345C5.hcd`, `firmware/brcmfmac43456-sdio.clockwork,r-01-uconsole.txt` | the ClockworkPi stock image | **no terms recorded anywhere** | `NOTICE-firmware.md` and `firmware/PROVENANCE.md` |
| files under `overlay/` that are a distribution package's own configuration, edited | the package named in the file's header | that package's licence | the package's own licence directory on an installed system; not vendored here |
| `overlay/usr/share/kbd/consolefonts/ter-powerline-v20b-table.psf.gz` | the `powerline/fonts` project's Terminus console font with the Powerline glyphs, the variant that carries its Unicode table (recorded as such by the lab's licence audit; 4634 bytes, sha256 `db1c6901…28a8`) | SIL Open Font License 1.1, with "Terminus Font" as a reserved font name | `overlay/usr/share/licenses/uconsole-r01-board/ter-powerline.LICENSE`, installed with the font |
| `overlay/usr/share/kbd/unimaps/ter-powerline-v20b.uni` | generated from that font file's table by `scripts/psf-table-to-uni.py`; `tests/run-tests.sh` T11 regenerates it and compares | as the font | as the font |

## Rules for whoever adds files

1. A third-party file keeps its upstream terms. Never put this project's licence on someone
   else's file, and never add a file whose terms you cannot name.
2. A new binary file is a decision, not a commit: the project ships exactly three, and
   `firmware/` accepting a fourth is how a vendor blob tree comes back.
3. Per-file provenance for the blobs lives in `firmware/PROVENANCE.md`; keep the checksum and the
   provenance in the same commit as any change to them.
