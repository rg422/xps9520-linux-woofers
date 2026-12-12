#!/usr/bin/env python3
"""Talk to the XPS 15 9520's two TI TAS2770 woofer amps through the ALC289's I2C master.

Everything here was read out of the Windows Realtek driver (RTKVHD64.sys 6.0.9954.x,
hdxdellsstcsmb2018.inf) -- see NOTES.md. The codec exposes an I2C master as Realtek
coefficients on NID 0x20:

    0x24 slave address (7-bit)     0x26 register        0x27 write data high
    0x28 write data low            0x29 control/status  0x2a/0x2b read data high/low

    control = 0x8000 | 0x3000 (1-byte register address) | 0x20 (go) [| 0x10 read]
    bit 14 (0x4000) = busy

The driver brackets every transfer with SET_DIGI_CONVERT_3 (verb 0x73E) = 0x80 on NID 0x06
and sets it back to 0 afterwards.

Amps: 0x41 = left woofer, 0x42 = right woofer.

    tas2770.py state                      show the I2C master registers (no bus traffic)
    tas2770.py read ADDR REG [REG ...]    read amp registers (read-only, harmless)
    tas2770.py write ADDR REG VAL         write one amp register
    tas2770.py init [--gain N] [--live]   Windows power-up sequence for both amps; ends
                                          muted (PWR_CTRL=1) unless --live
    tas2770.py mute | unmute | shutdown   PWR_CTRL on both amps (1 / 0 / 2)
    tas2770.py dump ADDR                  read registers 0x00..0x3f and 0x7d
"""
import os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hda import Codec  # noqa: E402

AMPS = (0x41, 0x42)
C_SLAVE, C_REG, C_WRH, C_WRL, C_CTRL, C_RDH, C_RDL = 0x24, 0x26, 0x27, 0x28, 0x29, 0x2A, 0x2B
CTRL_WRITE = 0xB020
CTRL_READ = 0xB030
BUSY = 0x4000
I2S_NID, VERB_GET_DC3, VERB_SET_DC3 = 0x06, 0xF3E, 0x73E

# Windows power-up table (RTKVHD64.sys, function at 0x14062bff4). ("D", ms) = delay.
# Register 0x03 (amp level) is replaced with the --gain value; Windows uses 0x09.
INIT = {
    0x41: [("D", 3), (0x00, 0x00), (0x7F, 0x00), (0x01, 0x01), ("D", 1), (0x3C, 0x11),
           (0x0C, 0x1A), (0x0F, 0x42), (0x10, 0x40), (0x03, None), (0x1C, 0x4C), (0x1D, 0x4E),
           (0x1B, 0x01), (0x19, 0x25), (0x18, 0x37), (0x1A, 0x40), (0x16, 0x76), (0x17, 0x10),
           (0x15, 0x15), (0x07, 0x86), (0x02, 0x01)],
    0x42: [("D", 3), (0x00, 0x00), (0x7F, 0x00), (0x01, 0x01), ("D", 1), (0x3C, 0x11),
           (0x0C, 0x2A), (0x0F, 0x46), (0x10, 0x44), (0x03, None), (0x1C, 0x4C), (0x1D, 0x4E),
           (0x1B, 0x01), (0x19, 0x25), (0x18, 0x37), (0x1A, 0x40), (0x16, 0x76), (0x17, 0x10),
           (0x15, 0x15), (0x07, 0x86), (0x02, 0x01)],
}
GAIN_DEFAULT = 0x09


class I2C:
    def __init__(self, codec):
        self.c = codec

    def __enter__(self):
        self.dc3 = self.c.verb(I2S_NID, VERB_GET_DC3, 0) & 0xFF
        self.c.verb(I2S_NID, VERB_SET_DC3, 0x80)
        return self

    def __exit__(self, *exc):
        self.c.verb(I2S_NID, VERB_SET_DC3, self.dc3)

    def _wait(self):
        for _ in range(50):
            st = self.c.coef_read(C_CTRL)
            if not st & BUSY:
                return st
            time.sleep(0.002)
        raise TimeoutError("I2C master stays busy (ctrl=0x%04x)" % st)

    def read(self, addr, reg):
        self.c.coef_write(C_SLAVE, addr)
        self._wait()
        self.c.coef_write(C_REG, reg)
        self.c.coef_write(C_CTRL, CTRL_READ)
        st = self._wait()
        return self.c.coef_read(C_RDL) & 0xFF, st

    def write(self, addr, reg, val):
        self.c.coef_write(C_SLAVE, addr)
        self._wait()
        self.c.coef_write(C_WRL, val)
        self.c.coef_write(C_REG, reg)
        self.c.coef_write(C_CTRL, CTRL_WRITE)
        return self._wait()


def state(c):
    for i in range(0x22, 0x2C):
        print("coef 0x%02x = 0x%04x" % (i, c.coef_read(i)))
    print("NID 0x06 DIGI_CONVERT_3 = 0x%02x" % (c.verb(I2S_NID, VERB_GET_DC3, 0) & 0xFF))


def run_table(bus, addr, table, gain):
    for reg, val in table:
        if reg == "D":
            time.sleep(val / 1000.0)
            continue
        if reg == 0x03:
            val = gain
        bus.write(addr, reg, val)


def _n(s):
    return int(s, 0)


def main(argv):
    if len(argv) < 2 or argv[1] in ("-h", "--help"):
        print(__doc__); return 1
    cmd, args = argv[1], argv[2:]
    c = Codec()
    saved = {i: c.coef_read(i) for i in (C_SLAVE, C_REG, C_WRH, C_WRL)}
    try:
        if cmd == "state":
            state(c)
            return 0
        with I2C(c) as bus:
            if cmd == "read":
                addr = _n(args[0])
                for r in args[1:]:
                    v, st = bus.read(addr, _n(r))
                    print("amp 0x%02x reg 0x%02x = 0x%02x   (ctrl after: 0x%04x)" % (addr, _n(r), v, st))
            elif cmd == "dump":
                addr = _n(args[0])
                vals = [bus.read(addr, r)[0] for r in list(range(0x40)) + [0x7D]]
                for row in range(0, 0x40, 16):
                    print("%02x: " % row + " ".join("%02x" % v for v in vals[row:row + 16]))
                print("7d: %02x" % vals[-1])
            elif cmd == "write":
                st = bus.write(_n(args[0]), _n(args[1]), _n(args[2]))
                print("amp 0x%02x reg 0x%02x <- 0x%02x   (ctrl after: 0x%04x)" % (_n(args[0]), _n(args[1]), _n(args[2]), st))
            elif cmd == "init":
                gain = GAIN_DEFAULT
                if "--gain" in args:
                    gain = _n(args[args.index("--gain") + 1])
                for a in AMPS:
                    run_table(bus, a, INIT[a], gain)
                if "--live" in args:
                    time.sleep(0.05)
                    for a in AMPS:
                        bus.write(a, 0x02, 0x00)
                print("init done (gain reg 0x03 = 0x%02x, %s)" % (gain, "active" if "--live" in args else "muted"))
            elif cmd in ("mute", "unmute", "shutdown"):
                v = {"mute": 0x01, "unmute": 0x00, "shutdown": 0x02}[cmd]
                for a in AMPS:
                    bus.write(a, 0x02, v)
                print("PWR_CTRL <- %d on both amps" % v)
            else:
                print(__doc__); return 1
    finally:
        if cmd != "state":
            for i, v in saved.items():
                c.coef_write(i, v)
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
