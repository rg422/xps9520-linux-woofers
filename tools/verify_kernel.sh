#!/bin/sh
# Check that the patched kernel driver (kernel/, DKMS xps-woofers) switches the woofer amps on
# for playback and off afterwards. Run as yourself from the repo root: sh tools/verify_kernel.sh
#
# Plays 6 s of 100 Hz to the built-in speakers. Reads the amps once ~1.8 s in, which falls between
# the driver's own checks (it looks at 0.02/0.12/0.62 s, then every 3 s), and once after the PCM
# has closed, so this never talks to the amps at the same moment as the driver.
set -eu
cd "$(dirname "$0")/.."
SINK=alsa_output.pci-0000_00_1f.3.analog-stereo
STATUS=/proc/asound/card0/pcm0p/sub0/status
WAV=$(mktemp --suffix=.wav)
trap 'rm -f "$WAV"' EXIT

amps() {
    for a in 0x41 0x42; do
        sudo python3 -I tools/tas2770.py read $a 0x02 0x0c 0x24 | sed 's/   (ctrl.*//'
    done
}

echo "module: $(modinfo -n snd_hda_codec_alc269)  taint: $(cat /sys/module/snd_hda_codec_alc269/taint)"
sudo -v
python3 -I -c "import sys; sys.path.insert(0, 'tools'); import woofer_test; woofer_test.tone(sys.argv[1], 100, 6, 0.25)" "$WAV"

echo "waiting for the speakers to go idle..."
while grep -q RUNNING "$STATUS" 2>/dev/null; do sleep 0.5; done
sleep 1

pw-play --target "$SINK" "$WAV" &
PLAY=$!
while ! grep -q RUNNING "$STATUS" 2>/dev/null; do sleep 0.02; done
sleep 1.5
echo "--- during playback (expect 0x02 = 00 active, 0x0c = 1a / 2a programmed):"
amps
wait $PLAY

echo "waiting for PipeWire to close the device (up to ~10 s)..."
while ! grep -q closed "$STATUS" 2>/dev/null; do sleep 0.5; done
sleep 0.5
echo "--- after close (expect 0x02 = 02 shutdown):"
amps
