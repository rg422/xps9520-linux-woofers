#!/usr/bin/env python3
"""Measure what the woofer amps add, with the built-in mic.

Plays a tone to the built-in speakers and records three windows: amps muted, amps
active (I2S DAC 0x06 fed + Windows init), amps muted again. Prints the level at the tone
frequency and its first harmonics for each window.

    woofer_measure.py [--freq HZ] [--amp A] [--gain N] [--sink ID] [--source ID]

Sets the mic to 0 dB gain (source volume 0.1, Internal Mic Boost 0) while measuring and
restores both afterwards.
"""
import argparse, os, subprocess, sys, tempfile, time, wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hda import Codec  # noqa: E402
import tas2770  # noqa: E402
from woofer_test import tone  # noqa: E402


def record(path, source, secs):
    p = subprocess.Popen(["pw-record", "--target", source, "--rate", "48000", "--channels", "1",
                          "--format", "s32", path])
    time.sleep(secs)
    p.terminate(); p.wait()


def level(path, freq):
    with wave.open(path) as w:
        x = np.frombuffer(w.readframes(w.getnframes()), dtype="<i4").astype(float) / 2**31
        rate = w.getframerate()
    x = x[int(0.3 * rate):]  # drop the start-up transient
    win = np.hanning(len(x))
    spec = np.abs(np.fft.rfft(x * win)) / (win.sum() / 2)
    f = np.fft.rfftfreq(len(x), 1 / rate)
    out = []
    for h in (1, 2, 3):
        band = (f > h * freq * 0.97) & (f < h * freq * 1.03)
        out.append(20 * np.log10(spec[band].max() + 1e-12))
    rms = 20 * np.log10(np.sqrt(np.mean(x ** 2)) + 1e-12)
    return out, rms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq", type=float, default=100)
    ap.add_argument("--amp", type=float, default=0.1)
    ap.add_argument("--gain", type=lambda s: int(s, 0), default=tas2770.GAIN_DEFAULT)
    ap.add_argument("--sink", default="59")
    ap.add_argument("--source", default="60")
    ap.add_argument("--mic-vol", default="0.1", help="source volume while measuring (0.1 = 0 dB)")
    ap.add_argument("--pin", action="append", default=[], metavar="NID=CTL",
                    help="set a pin's widget control while the amps are on (restored after)")
    ap.add_argument("--mic-boost", default="0", help="Internal Mic Boost step while measuring")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
    wav = os.path.join(tmp, "tone.wav")
    tone(wav, a.freq, 14, a.amp)
    vol = subprocess.run(["wpctl", "get-volume", a.source], capture_output=True, text=True).stdout.split()[1]
    boost = subprocess.run(["amixer", "-c0", "sget", "Internal Mic Boost"], capture_output=True, text=True).stdout
    boost = boost.strip().splitlines()[-1].split(":")[1].split()[1]
    subprocess.run(["wpctl", "set-volume", a.source, a.mic_vol])
    subprocess.run(["amixer", "-q", "-c0", "sset", "Internal Mic Boost", a.mic_boost])
    c = Codec()
    player = subprocess.Popen(["pw-play", "--target", a.sink, wav])
    try:
        time.sleep(1.0)
        stream = c.verb(0x02, 0xF06, 0) & 0xFF
        fmt = c.verb(0x02, 0xA00, 0) & 0xFFFF
        with tas2770.I2C(c) as bus:
            for amp in tas2770.AMPS:
                bus.write(amp, 0x02, 0x01)
        record(os.path.join(tmp, "off1.wav"), a.source, 3.5)
        c.verb(0x06, 0x200 | (fmt >> 8), fmt & 0xFF)
        c.verb(0x06, 0x706, stream)
        pins = {}
        for pv in a.pin:
            nid, ctl = (int(x, 0) for x in pv.split("="))
            pins[nid] = c.verb(nid, 0xF07, 0) & 0xFF
            c.verb(nid, 0x707, ctl)
        with tas2770.I2C(c) as bus:
            for amp in tas2770.AMPS:
                tas2770.run_table(bus, amp, tas2770.INIT[amp], a.gain)
            time.sleep(0.05)
            for amp in tas2770.AMPS:
                bus.write(amp, 0x02, 0x00)
        time.sleep(0.3)
        record(os.path.join(tmp, "on.wav"), a.source, 3.5)
        with tas2770.I2C(c) as bus:
            flags = {"0x%02x" % amp: " ".join("%02x" % bus.read(amp, r)[0] for r in (0x02, 0x22, 0x23, 0x24, 0x25))
                     for amp in tas2770.AMPS}
            for amp in tas2770.AMPS:
                bus.write(amp, 0x02, 0x01)
        record(os.path.join(tmp, "off2.wav"), a.source, 3.5)
        c.verb(0x06, 0x706, 0)
        for nid, ctl in pins.items():
            c.verb(nid, 0x707, ctl)
    finally:
        player.terminate(); player.wait()
        c.close()
        subprocess.run(["wpctl", "set-volume", a.source, vol])
        subprocess.run(["amixer", "-q", "-c0", "sset", "Internal Mic Boost", boost])
    print("tone %g Hz at %.0f dBFS, amp gain reg 0x%02x; pins %s; amp PWR/live0/live1/latch0/latch1 while on: %s" % (
        a.freq, 20 * np.log10(a.amp), a.gain, a.pin or "-", flags))
    print("%-6s %9s %9s %9s %9s" % ("", "f0 dB", "2f0 dB", "3f0 dB", "rms dB"))
    for name in ("off1", "on", "off2"):
        (h1, h2, h3), rms = level(os.path.join(tmp, name + ".wav"), a.freq)
        print("%-6s %9.1f %9.1f %9.1f %9.1f" % (name, h1, h2, h3, rms))
    return 0


if __name__ == "__main__":
    sys.exit(main())
