#!/usr/bin/env python3
"""Probe the ALC289 coefficient tunnel (coefs 0x22..0x26 on NID 0x20) for external amps.

For every candidate 7-bit address we issue the most harmless write a TAS2770 accepts:
register 0x00 (PAGE select) <- 0x00, which is already its value. We then watch the
tunnel's status word (coef 0x26) and data coefs to see whether an address behaves
differently, i.e. whether something acknowledged.

    tunnel_probe.py [COMMIT_WORD] [ADDR ...]       defaults: 0xb010, 0x40..0x4f
"""
import sys, time
from hda import Codec

c = Codec()
commit = int(sys.argv[1], 0) if len(sys.argv) > 1 else 0xB010
addrs = [int(a, 0) for a in sys.argv[2:]] or list(range(0x40, 0x50))

regs = lambda: tuple(c.coef_read(i) for i in (0x22, 0x23, 0x24, 0x25, 0x26))
print("before:", " ".join("%04x" % v for v in regs()))
for a in addrs:
    c.coef_write(0x22, a)
    c.coef_write(0x23, 0x00)     # PAGE register
    c.coef_write(0x24, 0x00)
    c.coef_write(0x25, 0x00)     # value 0 = page 0 (its reset value)
    c.coef_write(0x26, commit)
    trace = []
    for _ in range(6):
        trace.append(c.coef_read(0x26))
        time.sleep(0.002)
    r = regs()
    print("addr 0x%02x: 0x26 trace %s | after 22..26 = %s" % (
        a, " ".join("%04x" % t for t in trace), " ".join("%04x" % v for v in r)))
