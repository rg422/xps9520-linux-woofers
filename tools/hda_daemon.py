#!/usr/bin/env python3
"""Root helper: forwards HDA codec verbs from one unprivileged user to /dev/snd/hwC0D0.

The hwdep verb interface needs CAP_SYS_RAWIO. Start this once with sudo; it opens the
device, then serves a Unix socket that only the invoking user can connect to.
It does nothing except the HDA verb ioctl. Ctrl-C (or the client sending "quit") stops it.

    sudo python3 tools/hda_daemon.py
"""
import fcntl, os, socket, struct, sys

DEV = "/dev/snd/hwC0D0"
HDA_IOCTL_VERB_WRITE = 0xC0084811


def main():
    uid = int(os.environ.get("SUDO_UID", "0"))
    gid = int(os.environ.get("SUDO_GID", "0"))
    if os.geteuid() != 0 or uid == 0:
        sys.exit("run with sudo from your normal user account")
    path = f"/run/user/{uid}/hda-verb.sock"
    fd = os.open(DEV, os.O_RDWR)
    if os.path.exists(path):
        os.unlink(path)
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    srv.bind(path)
    os.umask(old)
    os.chown(path, uid, gid)
    os.chmod(path, 0o600)
    srv.listen(1)
    print(f"hda helper ready on {path} (only uid {uid} may connect). Ctrl-C to stop.", flush=True)
    try:
        while True:
            conn, _ = srv.accept()
            cred = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
            _, peer_uid, _ = struct.unpack("3i", cred)
            if peer_uid != uid:
                conn.close(); continue
            with conn, conn.makefile("rw") as f:
                for line in f:
                    line = line.strip()
                    if line == "quit":
                        return
                    try:
                        v = int(line, 16)
                        if not 0 <= v <= 0xFFFFFFFF:
                            raise ValueError
                        buf = bytearray(struct.pack("<II", v, 0))
                        fcntl.ioctl(fd, HDA_IOCTL_VERB_WRITE, buf, True)
                        f.write("%08x\n" % struct.unpack("<II", buf)[1])
                    except Exception as e:
                        f.write("ERR %s\n" % e)
                    f.flush()
    except KeyboardInterrupt:
        pass
    finally:
        os.unlink(path)
        os.close(fd)
        print("hda helper stopped.")


if __name__ == "__main__":
    main()
