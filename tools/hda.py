#!/usr/bin/env python3
"""Minimal HDA codec verb access through the hwdep device (/dev/snd/hwC0D0).

Same interface the alsa-tools `hda-verb` utility uses, without needing it installed.
Realtek vendor coefficients live on NID 0x20.

    hda.py coef-read IDX [IDX ...]          read Realtek coefficient(s)
    hda.py coef-write IDX VALUE             write a Realtek coefficient
    hda.py verb NID VERB PARAM              raw verb (12-bit VERB, 8-bit PARAM)
"""
import fcntl, os, struct, sys

DEV = os.environ.get("HDA_HWDEP", "/dev/snd/hwC0D0")
HDA_IOCTL_VERB_WRITE = 0xC0084811  # _IOWR('H', 0x11, struct hda_verb_ioctl{u32 verb; u32 res;})
VENDOR_NID = 0x20
AC_VERB_SET_COEF_INDEX = 0x500
AC_VERB_GET_PROC_COEF = 0xC00
AC_VERB_SET_PROC_COEF = 0x400


SOCK = "/run/user/%d/hda-verb.sock" % os.getuid()


class Codec:
    """Talks to the codec directly when we have CAP_SYS_RAWIO (root), otherwise through
    the root helper tools/hda_daemon.py."""
    def __init__(self, dev=DEV, use_helper=True):
        self.fd = self.sock = None
        try:
            self.fd = os.open(dev, os.O_RDWR)
        except (PermissionError, OSError):  # EACCES without root, EBUSY while the helper holds it
            if not use_helper:
                raise
            import socket
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            try:
                self.sock.connect(SOCK)
            except OSError:
                sys.exit("no access to %s and helper not running: sudo python3 tools/hda_daemon.py" % dev)
            self.f = self.sock.makefile("rw")

    def close(self):
        if self.fd is not None:
            os.close(self.fd)
        if self.sock is not None:
            self.f.close(); self.sock.close()

    def verb(self, nid, verb, param):
        """Send one verb; returns the 32-bit response. 4-bit verbs (0x4xx/0x5xx) carry
        the high byte of a 16-bit payload in the low bits of `verb`, like hda-verb."""
        v = (nid << 24) | (verb << 8) | param
        if self.fd is None:
            self.f.write("%08x\n" % v); self.f.flush()
            r = self.f.readline().strip()
            if r.startswith("ERR"):
                raise OSError(r)
            return int(r, 16)
        buf = bytearray(struct.pack("<II", v, 0))
        fcntl.ioctl(self.fd, HDA_IOCTL_VERB_WRITE, buf, True)
        return struct.unpack("<II", buf)[1]

    def coef_read(self, idx):
        self.verb(VENDOR_NID, AC_VERB_SET_COEF_INDEX, idx)
        return self.verb(VENDOR_NID, AC_VERB_GET_PROC_COEF, 0) & 0xFFFF

    def coef_write(self, idx, val):
        self.verb(VENDOR_NID, AC_VERB_SET_COEF_INDEX, idx)
        self.verb(VENDOR_NID, AC_VERB_SET_PROC_COEF | (val >> 8), val & 0xFF)


def _n(s):
    return int(s, 0)


def main(argv):
    if len(argv) < 2:
        print(__doc__); return 1
    c = Codec()
    cmd = argv[1]
    if cmd == "coef-read":
        for a in argv[2:]:
            print("coef 0x%02x = 0x%04x" % (_n(a), c.coef_read(_n(a))))
    elif cmd == "coef-write":
        c.coef_write(_n(argv[2]), _n(argv[3]))
        print("coef 0x%02x <- 0x%04x" % (_n(argv[2]), _n(argv[3])))
    elif cmd == "verb":
        print("0x%08x" % c.verb(_n(argv[2]), _n(argv[3]), _n(argv[4])))
    else:
        print(__doc__); return 1
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
