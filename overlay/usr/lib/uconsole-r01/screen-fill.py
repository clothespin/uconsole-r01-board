#!/usr/bin/env python3
"""Fill the console framebuffer with a solid colour: screen-fill.py R G B

kmscon owns the display and repaints asynchronously, so this is a best-effort
paint over its output: it stays until something redraws.
"""
import mmap, struct, sys

R, G, B = (int(x) for x in sys.argv[1:4])
fb = "/dev/fb0"
w, h, bpp = (int(x) for x in open("/sys/class/graphics/fb0/virtual_size").read().split(","))
stride = int(open("/sys/class/graphics/fb0/stride").read())
bpp = int(open("/sys/class/graphics/fb0/bits_per_pixel").read())

pix = bytes((B, G, R, 0)) if bpp == 32 else bytes((0, 0, 0, 0))
row = pix * (stride // len(pix))
with open(fb, "r+b") as f:
    m = mmap.mmap(f.fileno(), stride * h)
    for y in range(h):
        m[y * stride:(y + 1) * stride] = row
    m.flush()
    m.close()
print(f"filled {w}x{h} stride {stride} bpp {bpp} with rgb({R},{G},{B})")
