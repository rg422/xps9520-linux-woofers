#!/usr/bin/env python3
"""Record the TAS2770s' own V/I-sense feedback to see whether the woofers are driven.

The amps send voltage/current sense back over I2S into codec pin 0x18, which reaches
ADC 0x07 through selector 0x24 (Windows: SmartAMPVILoopbackPinId=0x18, ADCId=7).
While pw-record captures from the built-in mic source, this swaps the mic's ADC (0x08)
out for ADC 0x07, plays a tone, runs the amp init and pulses the amps on/off every
--pulse seconds, then restores everything and prints per-window levels.

    vi_sense.py [--freq HZ] [--amp A] [--p17 IDX] [--dac6] [--no-pin18] [--secs S]

--p17 IDX   connection index for pin 0x17 during the test (0=DAC 0x02, 1=0x03, 2=0x06)
--dac6      give DAC 0x06 the playback stream too
"""
import argparse, os, subprocess, sys, tempfile, time, wave

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from hda import Codec  # noqa: E402
import tas2770  # noqa: E402
from woofer_test import tone  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--freq", type=float, default=150)
    ap.add_argument("--amp", type=float, default=0.1)
    ap.add_argument("--secs", type=float, default=12)
    ap.add_argument("--pulse", type=float, default=2)
    ap.add_argument("--gain", type=lambda s: int(s, 0), default=tas2770.GAIN_DEFAULT)
    ap.add_argument("--p17", type=int, default=None)
    ap.add_argument("--dac6", action="store_true")
    ap.add_argument("--no-pin18", action="store_true")
    ap.add_argument("--activate", action="store_true",
                    help="with --no-init: just write PWR_CTRL=0 once playback is running")
    ap.add_argument("--no-init", action="store_true",
                    help="leave the amps exactly as they are: no init, no pulsing; one window per --pulse")
    ap.add_argument("--sink", default="59")
    ap.add_argument("--source", default="60")
    a = ap.parse_args()

    tmp = tempfile.mkdtemp(dir=os.environ.get("TMPDIR"))
    play_wav, rec_wav = os.path.join(tmp, "tone.wav"), os.path.join(tmp, "vi.wav")
    tone(play_wav, a.freq, a.secs + 2, a.amp)
    c = Codec()
    rec = subprocess.Popen(["pw-record", "--target", a.source, "--rate", "48000", "--channels", "2",
                            "--format", "s32", rec_wav], stdout=subprocess.DEVNULL)
    player = None
    restore = []  # (nid, set_verb, value)
    try:
        for _ in range(40):
            time.sleep(0.05)
            mic_stream = c.verb(0x08, 0xF06, 0) & 0xFF
            if mic_stream:
                break
        if not mic_stream:
            print("mic ADC 0x08 never got a stream"); return 1
        fmt = c.verb(0x08, 0xA00, 0) & 0xFFFF
        # route ADC 0x07 <- 0x24 <- pin 0x18 into the mic's stream
        restore += [(0x08, 0x706, mic_stream), (0x07, 0x706, 0),
                    (0x24, 0x701, c.verb(0x24, 0xF01, 0) & 0xFF),
                    (0x18, 0x707, c.verb(0x18, 0xF07, 0) & 0xFF)]
        amp_in = c.verb(0x07, 0xB00, 0x00) & 0xFF  # left input amp, index 0
        c.verb(0x08, 0x706, 0)
        c.verb(0x07, 0x200 | (fmt >> 8), fmt & 0xFF)
        c.verb(0x07, 0x370, 0x17)          # ADC 0x07 input amp: unmute, 0 dB
        c.verb(0x24, 0x701, 2)             # selector -> pin 0x18
        if not a.no_pin18:
            c.verb(0x18, 0x707, 0x20)
        c.verb(0x07, 0x706, mic_stream)

        player = subprocess.Popen(["pw-play", "--target", a.sink, play_wav])
        stream = 0
        for _ in range(40):
            time.sleep(0.05)
            stream = c.verb(0x02, 0xF06, 0) & 0xFF
            if stream:
                break
        pfmt = c.verb(0x02, 0xA00, 0) & 0xFFFF
        if a.dac6:
            c.verb(0x06, 0x200 | (pfmt >> 8), pfmt & 0xFF)
            c.verb(0x06, 0x706, stream)
            restore.append((0x06, 0x706, 0))
        if a.p17 is not None:
            restore.append((0x17, 0x701, c.verb(0x17, 0xF01, 0) & 0xFF))
            c.verb(0x17, 0x701, a.p17)
        t0 = time.time()
        with tas2770.I2C(c) as bus:
            if a.no_init:
              if a.activate:
                  time.sleep(0.2)
                  for amp in tas2770.AMPS:
                      bus.write(amp, 0x02, 0x00)
              marks = []
              while time.time() - t0 < a.secs:
                  marks.append((time.time(), None))
                  time.sleep(a.pulse)
              flags = {"0x%02x" % amp: " ".join("%02x" % bus.read(amp, r)[0] for r in (0x02, 0x24, 0x25))
                       for amp in tas2770.AMPS}
            else:
              for amp in tas2770.AMPS:
                  tas2770.run_table(bus, amp, tas2770.INIT[amp], a.gain)
              # windows: odd = amps active, even = amps muted
              marks = []
              on = False
              while time.time() - t0 < a.secs:
                  on = not on
                  for amp in tas2770.AMPS:
                      bus.write(amp, 0x02, 0x00 if on else 0x01)
                  marks.append((time.time(), on))
                  time.sleep(a.pulse)
              flags = {"0x%02x" % amp: " ".join("%02x" % bus.read(amp, r)[0] for r in (0x02, 0x24, 0x25))
                       for amp in tas2770.AMPS}
              for amp in tas2770.AMPS:
                  bus.write(amp, 0x02, 0x01)
    finally:
        if player and player.poll() is None:
            player.terminate(); player.wait()
        time.sleep(0.3)
        rec.terminate(); rec.wait()
        for nid, verb, val in reversed(restore):
            c.verb(nid, verb, val)
        try:
            c.verb(0x07, 0x370, amp_in)  # back to the saved (muted) input amp
        except NameError:
            pass
        c.close()

    with wave.open(rec_wav) as w:
        raw = np.frombuffer(w.readframes(w.getnframes()), dtype="<i4").reshape(-1, 2)
        # each 32-bit word carries two 16-bit sense values: high half then low half
        hi = (raw >> 16).astype(float) / 2**15
        lo = ((raw & 0xFFFF).astype(np.int32) - ((raw & 0x8000) << 1)).astype(float) / 2**15
        x = np.column_stack([hi[:, 0], lo[:, 0], hi[:, 1], lo[:, 1]])
        rate = w.getframerate()
    # the recording ends ~0.3 s after the last window; align windows from the end
    end_t = marks[-1][0] + a.pulse
    total = len(x) / rate
    print("pin17=%s dac6=%s pin18=%s  amp flags (PWR latch0 latch1) at end: %s" % (
        a.p17, a.dac6, not a.no_pin18, flags))
    print("16-bit halves: L.hi L.lo R.hi R.lo (dBFS of each half, level at the tone frequency)")
    print("window  amps      L.hi    L.lo    R.hi    R.lo")
    for i, (t, on) in enumerate(marks):
        s = total - 0.3 - (end_t - t) + 0.2
        e = s + a.pulse - 0.4
        seg = x[int(max(0, s) * rate):int(max(0, e) * rate)]
        if len(seg) < rate // 4:
            continue
        rms = 20 * np.log10(np.sqrt((seg ** 2).mean(axis=0)) + 1e-12)
        win = np.hanning(len(seg))[:, None]
        spec = np.abs(np.fft.rfft(seg * win, axis=0)) / (win.sum() / 2)
        f = np.fft.rfftfreq(len(seg), 1 / rate)
        band = (f > a.freq * 0.97) & (f < a.freq * 1.03)
        pk = 20 * np.log10(spec[band].max(axis=0) + 1e-12)
        print("%5d   %-4s  " % (i, "-" if on is None else "on" if on else "off") + " ".join("%7.1f" % v for v in pk))
    return 0


if __name__ == "__main__":
    sys.exit(main())
