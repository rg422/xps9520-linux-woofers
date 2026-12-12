#!/usr/bin/env python3
"""Quiet live test of the woofer path.

Plays a low tone to the built-in speakers, copies the speaker DAC's (NID 0x02) stream
tag + format onto the I2S DAC (NID 0x06), runs the Windows TAS2770 power-up sequence,
and afterwards mutes the amps and clears NID 0x06 again.

    woofer_test.py [--freq HZ] [--secs S] [--amp A] [--gain N] [--sink ID] [--keep]

--keep leaves the amps running and NID 0x06 configured when the tone ends.
"""
import argparse, math, os, struct, subprocess, sys, tempfile, time, wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hda import Codec  # noqa: E402
import tas2770  # noqa: E402


def tone(path, freq, secs, amp, rate=48000):
    n = int(secs * rate)
    fade = int(0.05 * rate)
    with wave.open(path, "wb") as w:
        w.setnchannels(2); w.setsampwidth(2); w.setframerate(rate)
        frames = bytearray()
        for i in range(n):
            g = min(1.0, i / fade, (n - 1 - i) / fade)
            s = int(32767 * amp * g * math.sin(2 * math.pi * freq * i / rate))
            frames += struct.pack("<hh", s, s)
        w.writeframes(bytes(frames))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq", type=float, default=100)
    ap.add_argument("--secs", type=float, default=15)
    ap.add_argument("--amp", type=float, default=0.1)
    ap.add_argument("--gain", type=lambda s: int(s, 0), default=tas2770.GAIN_DEFAULT)
    ap.add_argument("--sink", default=None)
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--pulse", type=float, default=0, metavar="S",
                    help="toggle the amps on/off every S seconds while the tone plays")
    ap.add_argument("--pin", action="append", default=[], metavar="NID=CTL",
                    help="set a pin's widget control while the amps run (restored unless --keep)")
    a = ap.parse_args()

    wav = os.path.join(tempfile.mkdtemp(), "tone.wav")
    tone(wav, a.freq, a.secs, a.amp)
    cmd = ["pw-play"] + (["--target", a.sink] if a.sink else []) + [wav]
    player = subprocess.Popen(cmd)
    c = Codec()
    try:
        stream = 0
        for _ in range(40):
            time.sleep(0.05)
            stream = c.verb(0x02, 0xF06, 0) & 0xFF
            if stream:
                break
        fmt = c.verb(0x02, 0xA00, 0) & 0xFFFF
        print("DAC 0x02: stream/channel 0x%02x, format 0x%04x" % (stream, fmt))
        if not stream:
            print("speaker DAC never got a stream; is the built-in sink the target?")
            return 1
        c.verb(0x06, 0x200 | (fmt >> 8), fmt & 0xFF)
        c.verb(0x06, 0x706, stream)
        print("DAC 0x06: stream/channel 0x%02x, format 0x%04x" % (c.verb(0x06, 0xF06, 0) & 0xFF, c.verb(0x06, 0xA00, 0) & 0xFFFF))
        pins = {}
        for pv in a.pin:
            nid, ctl = (int(x, 0) for x in pv.split("="))
            pins[nid] = c.verb(nid, 0xF07, 0) & 0xFF
            c.verb(nid, 0x707, ctl)
        saved = {i: c.coef_read(i) for i in (tas2770.C_SLAVE, tas2770.C_REG, tas2770.C_WRH, tas2770.C_WRL)}
        with tas2770.I2C(c) as bus:
            for amp in tas2770.AMPS:
                tas2770.run_table(bus, amp, tas2770.INIT[amp], a.gain)
            time.sleep(0.05)
            for amp in tas2770.AMPS:
                bus.write(amp, 0x02, 0x00)
            print("amps initialised and unmuted (gain reg 0x%02x)" % a.gain)
            time.sleep(0.5)
            for amp in tas2770.AMPS:
                print("amp 0x%02x PWR/live0/live1/latch0/latch1: %s" % (
                    amp, " ".join("%02x" % bus.read(amp, r)[0] for r in (0x02, 0x22, 0x23, 0x24, 0x25))))
        if a.pulse:
            on = True
            with tas2770.I2C(c) as bus:
                while player.poll() is None:
                    time.sleep(a.pulse)
                    on = not on
                    for amp in tas2770.AMPS:
                        bus.write(amp, 0x02, 0x00 if on else 0x01)
        player.wait()
        if not a.keep:
            with tas2770.I2C(c) as bus:
                for amp in tas2770.AMPS:
                    bus.write(amp, 0x02, 0x01)
            c.verb(0x06, 0x706, 0)
            for nid, ctl in pins.items():
                c.verb(nid, 0x707, ctl)
            print("amps muted, DAC 0x06 cleared, pins restored")
        for i, v in saved.items():
            c.coef_write(i, v)
    finally:
        if player.poll() is None:
            player.terminate()
        c.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
