#!/usr/bin/env python3
"""Sweep measurement with PipeWire's pw-play / pw-record (no PortAudio needed).

Writes the same layout as the xps9520-audio-kit's tools/measure.py (sweep.wav, inverse.wav,
noise_floor_mic.wav, <run>_mic.wav, meta.json) so its analyze.py works on the result.

    measure_pw.py OUTDIR [--sink NODE_NAME] [--source NODE_NAME] [--levels -20,-8] [--channels L,R,LR]
                  [--sink-vol 0.673] [--mic-vol 0.1] [--mic-boost 0] [--note TEXT]

Sink volume, mic volume and "Internal Mic Boost" are set for the run and restored after.
"""
import argparse, datetime, json, os, platform, subprocess, sys, time

import numpy as np
import soundfile as sf

FS = 48000


def ess(f1=20.0, f2=20000.0, T=8.0, fs=FS):
    """Farina exponential sine sweep + inverse filter (identical to the kit's measure.py)."""
    t = np.arange(int(T * fs)) / fs
    R = np.log(f2 / f1)
    x = np.sin(2 * np.pi * f1 * T / R * (np.exp(t * R / T) - 1.0))
    fi, fo = int(0.05 * fs), int(0.01 * fs)
    x[:fi] *= 0.5 - 0.5 * np.cos(np.pi * np.arange(fi) / fi)
    x[-fo:] *= 0.5 + 0.5 * np.cos(np.pi * np.arange(fo) / fo)
    inv = x[::-1] * np.exp(-t * R / T)
    X = np.fft.rfft(x, 2 * len(x)); I = np.fft.rfft(inv, 2 * len(x))
    k = np.argmin(np.abs(np.fft.rfftfreq(2 * len(x), 1 / fs) - 1000))
    inv /= np.abs(X[k] * I[k])
    return x.astype(np.float32), inv.astype(np.float32)


def node_id(name):
    """wpctl wants the numeric id; pw-play/pw-record --target want the node name (ids are ignored)."""
    for o in json.loads(subprocess.run(["pw-dump"], capture_output=True, text=True).stdout):
        if (o.get("type") == "PipeWire:Interface:Node"
                and o.get("info", {}).get("props", {}).get("node.name") == name):
            return str(o["id"])
    sys.exit("no PipeWire node named %r (see: wpctl status, wpctl inspect ID)" % name)


def get_volume(node):
    return subprocess.run(["wpctl", "get-volume", node], capture_output=True, text=True).stdout.split()[1]


def get_boost():
    out = subprocess.run(["amixer", "-c0", "sget", "Internal Mic Boost"], capture_output=True, text=True).stdout
    return out.strip().splitlines()[-1].split(":")[1].split()[0]


CAPTURE_SINK = False  # --capture-sink: record a sink's monitor (digital loopback) instead of a mic


def record_while(cmd_play, source, path, pre=0.3, post=0.5):
    extra = ["-P", "{ stream.capture.sink = true }"] if CAPTURE_SINK else []
    rec = subprocess.Popen(["pw-record", "--target", source, "--rate", str(FS), "--channels", "2",
                            "--format", "f32"] + extra + [path], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(pre)
    if cmd_play:
        subprocess.run(cmd_play, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    time.sleep(post)
    rec.terminate(); rec.wait()
    x, fs = sf.read(path, dtype="float32", always_2d=True)
    assert fs == FS, fs
    return x


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("out")
    ap.add_argument("--sink", default="alsa_output.pci-0000_00_1f.3.analog-stereo", help="node.name")
    ap.add_argument("--source", default="alsa_input.pci-0000_00_1f.3.analog-stereo", help="node.name")
    ap.add_argument("--levels", default="-20,-8")
    ap.add_argument("--channels", default="L,R,LR")
    ap.add_argument("--sink-vol", default="0.673", help="0.673 = -10.3 dB, the Windows reference volume")
    ap.add_argument("--mic-vol", default="0.1")
    ap.add_argument("--mic-boost", default="0")
    ap.add_argument("--note", default="")
    ap.add_argument("--capture-sink", metavar="SINK_NODE_NAME",
                    help="record this sink's monitor instead of the mic: the exact digital response of "
                         "whatever feeds it (e.g. --sink easyeffects_sink --capture-sink <speaker sink>)")
    a = ap.parse_args()
    global CAPTURE_SINK
    if a.capture_sink:
        CAPTURE_SINK, a.source = True, a.capture_sink

    out = os.path.abspath(a.out); os.makedirs(out, exist_ok=True)
    sweep, inv = ess()
    sf.write(os.path.join(out, "sweep.wav"), sweep, FS, subtype="FLOAT")
    sf.write(os.path.join(out, "inverse.wav"), inv, FS, subtype="FLOAT")
    meta = dict(tag=os.path.basename(out), time=datetime.datetime.now().isoformat(),
                platform=platform.platform(), fs=FS, sweep=dict(f1=20, f2=20000, T=8.0), note=a.note,
                play_device="pipewire node %s" % a.sink, mic_device="pipewire node %s" % a.source,
                linux=dict(sink_volume=a.sink_vol, mic_volume=a.mic_vol, mic_boost=a.mic_boost), runs=[])

    sink_id, src_id = node_id(a.sink), node_id(a.source)
    saved = (get_volume(sink_id), get_volume(src_id), get_boost())
    subprocess.run(["wpctl", "set-volume", sink_id, a.sink_vol]); subprocess.run(["wpctl", "set-mute", sink_id, "0"])
    if not CAPTURE_SINK:
        subprocess.run(["wpctl", "set-volume", src_id, a.mic_vol])
        subprocess.run(["amixer", "-q", "-c0", "sset", "Internal Mic Boost", a.mic_boost])
    try:
        n = record_while(None, a.source, os.path.join(out, "noise_floor_mic.wav"), pre=3.0, post=0)
        meta["noise_floor_dbfs"] = float(20 * np.log10(np.std(n[len(n) // 3:]) + 1e-12))
        print("mic noise floor: %.1f dBFS" % meta["noise_floor_dbfs"])
        if meta["noise_floor_dbfs"] < -150 and not CAPTURE_SINK:
            raise SystemExit("the mic records digital silence: wrong source?")
        pre, post = np.zeros(int(0.5 * FS), np.float32), np.zeros(int(2.0 * FS), np.float32)
        for lvl in [float(v) for v in a.levels.split(",")]:
            g = 10 ** (lvl / 20)
            for chs in a.channels.split(","):
                sig = np.concatenate([pre, sweep * g, post])
                st = np.zeros((len(sig), 2), np.float32)
                if "L" in chs: st[:, 0] = sig
                if "R" in chs: st[:, 1] = sig
                name = "%s_%ddB" % (chs, int(lvl))
                play_wav = os.path.join(out, "_play.wav")
                sf.write(play_wav, st, FS, subtype="FLOAT")
                print("playing", name, "...", flush=True)
                f = name + "_mic.wav"
                m = record_while(["pw-play", "--target", a.sink, play_wav], a.source, os.path.join(out, f))
                os.remove(play_wav)
                peak = float(20 * np.log10(np.max(np.abs(m[FS:] - np.mean(m[FS:], 0))) + 1e-12))
                print("   mic peak %.1f dBFS" % peak)
                meta["runs"].append(dict(name=name, level_dbfs=lvl, excite=chs, mic=f, mic_peak_dbfs=peak))
                time.sleep(0.5)
    finally:
        subprocess.run(["wpctl", "set-volume", sink_id, saved[0]])
        if not CAPTURE_SINK:
            subprocess.run(["wpctl", "set-volume", src_id, saved[1]])
            subprocess.run(["amixer", "-q", "-c0", "sset", "Internal Mic Boost", saved[2]])
    with open(os.path.join(out, "meta.json"), "w") as fh:
        json.dump(meta, fh, indent=2)
    print("saved to", out)


if __name__ == "__main__":
    sys.exit(main())
