#!/usr/bin/env python3
"""Print a kbd `loadunimap`-format Unicode map (.uni) from a PSF font's built-in table.

The .uni format that `loadunimap` and `setfont -u` read is one line per mapping:

    0x<fontpos> U+<codepoint>

kbd's PSF2 reader always treats the Unicode table as UTF-8 codepoints separated by
0xFF (see src/libkfont/psffontop.c, utf8 = 1 for PSF2), while PSF1 tables are UCS-2
separated by 0xFFFF. Both are handled here.

Usage: psf-table-to-uni.py FONT.psf[.gz] > font.uni
"""

import gzip
import struct
import sys

PSF1_MAGIC = b"\x36\x04"
PSF2_MAGIC = b"\x72\xb5\x4a\x86"
SEP = {1: 0xFFFF, 2: 0xFF}      # PSF1: UCS-2 terminator, PSF2: UTF-8 terminator
SEQ = {1: 0xFFFE, 2: 0xFE}      # start-of-sequence marker


def read_table(raw):
    """Return (numglyphs, list of codepoint groups)."""
    if raw[:2] == PSF1_MAGIC:
        mode, charsize = raw[2], raw[3]
        numglyphs = 512 if mode & 0x01 else 256
        hastable = mode & 0x02
        offset = 4 + numglyphs * charsize
        utf8 = False
    elif raw[:4] == PSF2_MAGIC:
        version, headersize, flags, numglyphs, charsize, height, width = \
            struct.unpack("<7I", raw[4:32])
        hastable = flags & 1
        offset = headersize + numglyphs * charsize
        utf8 = True
    else:
        sys.exit("not a PSF1 or PSF2 font")

    groups = [[] for _ in range(numglyphs)]
    if not hastable:
        return numglyphs, groups, False

    table = raw[offset:]
    i, glyph, seq = 0, 0, False
    while i < len(table) and glyph < numglyphs:
        if utf8:
            if table[i] == SEP[2]:
                i += 1
                glyph += 1
                seq = False
                continue
            if table[i] == SEQ[2]:
                i += 1
                seq = True
                continue
            # decode one UTF-8 codepoint
            b = table[i]
            n = 1 if b < 0x80 else 2 if b < 0xE0 else 3 if b < 0xF0 else 4
            try:
                cp = ord(table[i:i + n].decode("utf-8"))
            except UnicodeDecodeError:
                i += 1
                continue
            i += n
        else:
            cp = struct.unpack_from("<H", table, i)[0]
            i += 2
            if cp == SEP[1]:
                glyph += 1
                seq = False
                continue
            if cp == SEQ[1]:
                seq = True
                continue
        if not seq and cp <= 0xFFFF:
            groups[glyph].append(cp)
    return numglyphs, groups, True


def main(argv):
    if len(argv) != 2:
        sys.exit(__doc__)
    raw = open(argv[1], "rb").read()
    if raw[:2] == b"\x1f\x8b":
        raw = gzip.decompress(raw)
    numglyphs, groups, hastable = read_table(raw)
    if not hastable:
        sys.exit("font has no Unicode table")
    mapped = 0
    for fontpos, cps in enumerate(groups):
        for cp in cps:
            print("0x%02x\tU+%04x" % (fontpos, cp))
            mapped += 1
    print("# %d mappings from %d glyphs" % (mapped, numglyphs), file=sys.stderr)


if __name__ == "__main__":
    main(sys.argv)