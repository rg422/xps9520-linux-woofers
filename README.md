# xps9520-linux-woofers

Makes the two woofers of the **Dell XPS 15 9520** (Realtek ALC289, PCI subsystem `1028:0b19`)
play under Linux.

On a stock kernel only the tweeters play, so the laptop sounds thin and tinny. The woofers are
driven by two **TI TAS2770** smart amplifiers that aren't described in ACPI. They sit behind the
Realtek codec's own I2C master. Nothing on Linux ever programs or powers them up, so they stay
silent. Dell's Windows Realtek driver programs them over that I2C link. This repo does the same
thing on Linux, with the same register values.

Status: working on Ubuntu 26.04, kernel `7.0.0-1022-oem`. As of December 2026, mainline Linux
does not handle these amps.

## How it works

- **Amps:** I2C addresses `0x41` (left) and `0x42` (right). They are reached through Realtek
  vendor coefficients `0x24` (slave), `0x26` (register), `0x28` (data), `0x29` (control) and
  `0x2b` (read data) on NID `0x20`.
- **Audio path:** the amps get their audio as I2S from codec pin `0x17`, fed by DAC `0x02`.
- **Idle behaviour:** the amps shut themselves down when the I2S clock stops (codec idle) and
  don't come back by themselves. They have to be switched on again for each playback.

[NOTES.md](NOTES.md) has the full investigation: the Windows driver analysis, register tables and
measurements.

## Install

There are two parts. Install both: the service covers the woofers on any kernel the DKMS module
isn't built for.

### 1. Fallback service (any kernel)

A small root daemon. It watches the PCM status and switches the amps on over the codec's hwdep
device whenever playback starts.

```sh
sudo sh service/install.sh      # remove with: sudo sh service/uninstall.sh
```

### 2. Kernel driver (DKMS, recommended)

A patched `snd-hda-codec-alc269` with a new fixup, `ALC289_FIXUP_DELL_TAS2770`. It programs the
amps at probe and on every resume, switches them on in the playback hook and off when the last
stream closes. While this driver is loaded, the service stands down by itself.

```sh
sudo apt install make linux-headers-$(uname -r) dkms
sudo sh kernel/install-dkms.sh  # remove with: sudo sh kernel/uninstall-dkms.sh
```

With Secure Boot on, the script queues the DKMS signing key for enrollment. At the next boot,
pick **Enroll MOK → Continue → Yes** on the blue screen and type the password you chose.

**The DKMS package only builds for `7.0.0-1022-oem`**, on purpose. `kernel/src` is that kernel's
own driver source plus [the patch](kernel/alc289-dell-tas2770.patch). The module shares private
structures with the distribution's `snd-hda-codec-realtek-lib`, so building it against a
different kernel could corrupt memory without any warning. For another kernel:

1. Fetch that kernel's `sound/hda/codecs/realtek/alc269.c` and `realtek.h`.
2. Apply the patch.
3. Update `BUILD_EXCLUSIVE_KERNEL` in `kernel/dkms.conf`.

### Check it

```sh
sh tools/verify_kernel.sh
```

This plays 6 s of 100 Hz and reads both amps during and after playback. Expect `0x02 = 00` while
playing and `02` afterwards.

## Speaker tuning (EasyEffects)

The woofers now get the full-range signal. [`easyeffects/XPS 15 Woofers.json`](easyeffects/)
is a preset measured against a Windows (Waves MaxxAudio) sweep of the same laptop. It gets
within ~2 dB of Windows from 200 Hz to 8 kHz, with a 100 Hz high-pass to protect the woofers
and less bass boost than Waves, since there is no speaker protection here. Install:

```sh
cp "easyeffects/XPS 15 Woofers.json" ~/.local/share/easyeffects/output/
easyeffects -l "XPS 15 Woofers"
```

![Response vs Windows](docs/response-2026-12-11.png)

## Caveats

- **No speaker protection:** Windows runs TI's speaker-protection algorithm. Linux doesn't. The
  amp level is kept at Windows' value (`0x09`), but avoid sustained very loud bass at full
  volume.
- **Use at your own risk:** this writes vendor registers based on reverse engineering.
- **Other Dell models:** the Precision 5570 (`1028:0b1a`) likely has the same hardware, but it
  is untested and not enabled.

## Layout

| Path | What |
|---|---|
| `kernel/` | Patch, out-of-tree source (`kernel/src`), unmodified original (`kernel/orig`), DKMS config and scripts |
| `service/` | systemd unit and install/uninstall scripts for the fallback daemon |
| `tools/` | Investigation and test tools: `tas2770.py` (amp register access), `vi_sense.py` (records the amps' V/I feedback), `woofer_test.py`, `measure_pw.py` (sweep measurement), RE helpers |
| `NOTES.md` | Investigation log |
| `WINDOWS_COLLECT.md` | How the Windows driver files were collected for analysis |

## License

Everything in this repo is [MIT](LICENSE), except the kernel code: the files under
`kernel/src` and `kernel/orig` come from the Linux kernel and stay GPL-2.0 (see their SPDX
headers), and so does [the patch](kernel/alc289-dell-tas2770.patch) to them.
