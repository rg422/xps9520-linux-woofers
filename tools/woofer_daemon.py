#!/usr/bin/env python3
"""xps-woofers: keep the Dell XPS 15 9520's TAS2770 woofer amps playing on Linux.

Runs as root (it needs the codec's hwdep device). Polls the speaker PCM's status; when
playback starts it checks both amps through the ALC289's I2C master:

  - registers lost (after boot / suspend: TDM_CFG2 is not our value) -> Windows init table
  - otherwise, amp not active (it shuts itself down whenever the I2S clock stops) -> PWR_CTRL=0

While playback runs it re-checks every few seconds. The hwdep device is opened only for
each check, so the manual tools still work (but not while hda_daemon.py holds it).

    woofer_daemon.py [--gain N] [--interval S] [--verbose]
"""
import argparse, glob, os, re, signal, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hda import Codec  # noqa: E402
import tas2770  # noqa: E402

TDM_CFG2 = {0x41: 0x1A, 0x42: 0x2A}  # what the init table writes; reset value is 0x0a


def log(msg):
    print(msg, flush=True)


def find_card():
    for codec in sorted(glob.glob("/proc/asound/card[0-9]*/codec#0")):
        txt = open(codec).read()
        if "ALC289" in txt and re.search(r"Subsystem Id: 0x10280b19", txt):
            card = codec.split("/")[3][4:]
            return ("/proc/asound/card%s/pcm0p/sub0/status" % card, "/dev/snd/hwC%sD0" % card)
    return None, None


def playing(status_path):
    try:
        with open(status_path) as f:
            return "RUNNING" in f.read(200)
    except OSError:
        return False


def ensure_on(dev, gain, verbose):
    c = Codec(dev, use_helper=False)
    try:
        with tas2770.I2C(c) as bus:
            actions = []
            needs_init = [a for a in tas2770.AMPS if bus.read(a, 0x0C)[0] != TDM_CFG2[a]]
            for a in needs_init:
                tas2770.run_table(bus, a, tas2770.INIT[a], gain)
            if needs_init:
                time.sleep(0.05)
                actions.append("init " + ",".join("0x%02x" % a for a in needs_init))
            for a in tas2770.AMPS:
                pwr = bus.read(a, 0x02)[0]
                if pwr & 0x03:
                    bus.write(a, 0x02, pwr & ~0x03)
                    actions.append("on 0x%02x (was %02x)" % (a, pwr))
            if actions or verbose:
                state = " ".join("0x%02x:%02x" % (a, bus.read(a, 0x02)[0]) for a in tas2770.AMPS)
                log("%s -> PWR_CTRL %s" % ("; ".join(actions) or "ok", state))
    finally:
        c.close()


def kernel_handles_amps():
    """True when the loaded codec driver is the DKMS build from kernel/ (taint flag O = out of tree).

    Both talking to the amps at once would interleave I2C transfers on the codec."""
    try:
        with open("/sys/module/snd_hda_codec_alc269/taint") as fh:
            return "O" in fh.read()
    except OSError:
        return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--gain", type=lambda s: int(s, 0), default=tas2770.GAIN_DEFAULT)
    ap.add_argument("--interval", type=float, default=3.0)
    ap.add_argument("--verbose", action="store_true")
    a = ap.parse_args()
    if not 0 <= a.gain <= 0x14:
        sys.exit("gain must be 0x00..0x14")
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    status, dev = None, None
    while status is None:
        status, dev = find_card()
        if status is None:
            time.sleep(2)
    if kernel_handles_amps():
        log("snd_hda_codec_alc269 is the patched out-of-tree build (xps-woofers DKMS); "
            "it drives the amps itself, nothing to do")
        return 0
    log("watching %s, codec %s, amp gain 0x%02x" % (status, dev, a.gain))

    was_playing, next_check, errors = False, 0.0, 0
    while True:
        now = time.monotonic()
        if playing(status):
            if not was_playing:
                time.sleep(0.03)  # let the I2S clock start
                next_check = 0.0
            if now >= next_check:
                try:
                    ensure_on(dev, a.gain, a.verbose)
                    errors = 0
                    # check again soon after a start, then every --interval seconds
                    next_check = now + (0.3 if not was_playing else a.interval)
                except (OSError, TimeoutError) as e:
                    errors += 1
                    if errors <= 3 or errors % 100 == 0:
                        log("amp check failed (%s)" % e)
                    next_check = now + 1.0
            was_playing = True
        else:
            was_playing = False
        time.sleep(0.05)


if __name__ == "__main__":
    sys.exit(main())
