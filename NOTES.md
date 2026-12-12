# xps9520-linux-woofers — investigation notes

Goal: make the two woofers of the Dell XPS 15 9520 (Realtek ALC289, subsystem 1028:0b19)
play under Linux. Today only one speaker pair plays; bass is ~22 dB down vs a 1 kHz tone.

## Findings (2026-12-10, kernel 7.0.0-1022-oem, Ubuntu 26.04)

- Driver: legacy `snd_hda_intel` (SOF modules loaded but not bound). Kernel applies
  `ALC289_FIXUP_DUAL_SPK` (pins 0x14 "Speaker" and 0x17 "Bass Speaker", both on DAC 0x02).
- Acoustic test (built-in mic): 130 Hz tone is 22.5 dB below a 1 kHz tone at the same level,
  ~15 dB above room noise. User hears/feels nothing at 130 Hz. Muting either pin's switch
  silences almost all output, so the switches don't isolate woofers vs tweeters.
- Windows (from xps9520-audio-kit registry dump, Realtek driver 6.0.9954.2, HDXDELLSSTCSMB2018.inf):
  `ExtAmp\supportTAS2770=1`, `SmartAMPVILoopbackPinId=0x18`, `SmartAMPVILoopbackADCId=7`,
  `I2SInPinId=0x18`, `ADCForI2SIn=7`. Intel SST DSP chain on the speaker pin ends in
  `tisa_2p2` (TI smart-amp protection). So: woofers = TI TAS2770 smart amps, fed digitally,
  with I/V-sense coming back into the codec via pin 0x18 / ADC 7.
- ACPI (DSDT + SSDTs, decompiled into acpi/): no TAS2770 / TI amp device anywhere.
  `TXNW3643` = TI LM3643 camera flash driver (status 0). `I2C0.HDAC` = Intel reference I2S-codec
  placeholder (INT34C2 / 10EC1308 options, status 0). → amps are not described to the OS;
  the Windows Realtek driver must configure them itself, through the codec.
- `i2cdetect -r 15 0x38 0x4f` (I2C0, only PCH bus without ACPI clients): nothing.
- ALC289 coefs 0x22..0x26 (NID 0x20) read 0000 8804 0042 0000 0002 at idle. Writing the
  ALC298-style tunnel sequence (0x22 addr, 0x23 reg, 0x25 val, 0x26 0xb010) to 0x40..0x4f:
  "go" bit never self-clears for any address → not the same tunnel (or not enabled).
  Values were restored afterwards.

## Windows driver analysis (RTKVHD64.sys, hdxdellsstcsmb2018.inf_amd64_cdac6fad296617e5)

Tools: `tools/re/xref.py` (string -> referencing code), `tools/re/verbscan.py`.

- `ExtAmp\supportTAS2770` -> on every codec power-state change the driver runs a
  TAS2770 routine (VA 0x14062bff4) that sends register tables to two I2C addresses:
  **0x41 (left) and 0x42 (right)**, 7-bit. Power-up table per amp:
  `delay 3ms; 00=00 7f=00 01=01 (reset); delay 1ms; 3c=11; 0c=1a|2a (TDM RX: 24-bit in
  32-bit slots, left|right channel); 0f=42|46 10=40|44 (V/I sense slots); 03=09 (amp level);
  1c=4c 1d=4e 1b=01 19=25 18=37 1a=40 16=76 17=10 15=15; 07=86; 02=01 (mute);
  delay 50ms; 02=00 (active)`.
  Power-down: `07=86 02=01 delay 1ms 02=02` (shutdown).
- Transport = the **ALC289's built-in I2C master**, driven through NID 0x20 coefficients
  (I2C object, VA 0x14016a434 / write 0x14016cfc0 / read 0x14016c720):
  `0x24 slave, 0x25 reg high, 0x26 reg, 0x27/0x28 write data H/L, 0x29 control,
  0x2a/0x2b read data H/L`. Control = `0x8000 | 0x3000 (8-bit reg) | 0x20 go | 0x10 read`
  → write 0xb020, read 0xb030; bit 14 = busy. Each transfer is bracketed by
  `NID 0x06 SET_DIGI_CONVERT_3 (0x73E) = 0x80` ... `= 0`.
  Evidence on the real chip: after booting from Windows, coef 0x24 = 0x0042 and
  0x26 = 0x0002, i.e. "last write: amp 0x42, register 0x02" = the final unmute above.
  (The earlier ALC298-style probe used the wrong layout: 0x22/0x23 are not part of it.)
- Audio path: strings `Dac6ToI2SOut`, `I2SOutHookDac6`; NID 0x06 is an Audio Output
  converter with no pin. → the woofers get audio from **DAC 0x06 over I2S**, not from
  pin 0x17. DAC 0x06 must be given the same stream tag/format as the main DAC (Windows
  does this: `SupportSetStreamIdTimer`, `BeforeSetStreamId,I2SOut`).

## Hardware results (2026-12-10)

- I2C master confirmed: `tas2770.py read 0x41 0x7d` -> 0x20 on both 0x41 and 0x42; empty
  addresses read 0xff. Transfers complete immediately (ctrl ends 0xb010, busy clear).
- **The audio path is pin 0x17** ("Bass Speaker", connection list 0x02*/0x03/0x06): it is
  the codec's I2S port to the amps. Its pin control gates the I2S clock (pin 0x17 off ->
  amps latch clock error 0x24=0x04 and drop to PWR_CTRL=2). DAC 0x06 is not needed.
  Windows registry agrees: `Pin14=4`, `Pin17=4` (both speakers).
- After the Windows init + `02=00`, the amps play whatever DAC 0x02 plays. Verified two ways:
  - V/I-sense loopback (`tools/vi_sense.py`: pin 0x18 IN, selector 0x24 -> 0x18, ADC 0x07
    swapped into the mic capture stream): with a -20 dBFS 150 Hz tone at sink volume 0.48
    the sense data shows the tone at about -46 dBFS (V) / -58 dBFS (I) with the amps active
    and only noise (about -105 dBFS) when they are muted. Each 32-bit I2S word = two
    16-bit sense values, left word = amp 0x41, right word = amp 0x42.
  - Listening: woofers alone (pin 0x14 off), sink volume 1.0, 150 Hz at -12 dBFS: clearly audible.
  - The first "silent" tests were just far too quiet (-20 dBFS tone minus 19 dB software
    volume into the amps' 15.5 dBV gain = about 0.1 V).
- When playback stops the codec idles, the I2S clock stops, and the amps latch a clock
  error and shut down (PWR_CTRL 0x02). They do **not** restart on their own when audio
  resumes, but one `02=00` write per amp after the stream is running brings them back.
  Register contents survive, so the full init is only needed after a power loss.

## Permanent fix (2026-12-11)

Two layers; only one ever talks to the amps.

**Kernel driver (primary)**: `kernel/`. The 7.0.0-1022-oem source of
`sound/hda/codecs/realtek/alc269.c` (Launchpad `~canonical-kernel/.../linux-oem/+git/resolute`,
tag `Ubuntu-oem-7.0-7.0.0-1022.22`; `kernel/orig/alc269.c` is unmodified), plus
`kernel/alc289-dell-tas2770.patch`. It adds fixup `ALC289_FIXUP_DELL_TAS2770` (model
`dell-tas2770`), chained to `ALC289_FIXUP_DUAL_SPK`, and points quirk 1028:0b19 at it:
- I2C through coefs 0x24/0x26/0x28/0x29/0x2b, each transfer bracketed by NID 0x06 DC3=0x80,
  under `coef_mutex`.
- `HDA_FIXUP_ACT_INIT` (probe and every resume): run the Windows init table on any amp whose
  TDM_CFG2 (0x0c) isn't 1a/2a; leaves it muted.
- Playback hook: PREPARE re-programs if needed and sets PWR_CTRL active (only while pin 0x17
  is enabled, i.e. no headphones), then a delayed work re-checks at +20/+100/+500 ms and
  every 3 s. CLOSE of the last stream: mute, then shutdown.
- Built out of tree (`Kbuild` builds only snd-hda-codec-alc269.ko; the rest stays the distro's).
  `sudo sh kernel/install-dkms.sh` installs it as DKMS `xps-woofers/1.0` into `updates/dkms`,
  signed with the Ubuntu DKMS MOK (`/var/lib/shim-signed/mok/MOK.der`, enrolled 2026-12-11;
  Secure Boot is on, lockdown=integrity). `sudo sh kernel/uninstall-dkms.sh` removes it.
- `BUILD_EXCLUSIVE_KERNEL` pins it to 7.0.0-1022-oem: the module shares `struct alc_spec`
  with the distro's snd-hda-codec-realtek-lib, and modversions would not catch a layout
  change. For a new kernel: fetch that kernel's alc269.c/realtek.h, apply the patch, bump the
  regex.

**Service (fallback)**: `service/` installs `tools/woofer_daemon.py` as `xps-woofers.service`
(root, hardened). It polls the PCM status and re-activates the amps over hwdep. It exits at
start if `/sys/module/snd_hda_codec_alc269/taint` has `O` (the DKMS build is loaded), so on
this kernel it stands down and on any other kernel it keeps the woofers working.

Verify with `sh tools/verify_kernel.sh` (reads the amps mid-tone and after close).

## Speaker tuning (2026-12-11)

Sweeps with `tools/measure_pw.py` (20 Hz–20 kHz ESS, −20 dBFS, built-in mic at volume 0.3 /
boost 0, speaker sink at 0.673 = Windows' −10.3 dB) compared with the kit's
`win_maxxaudio_on` run, both normalised at 1 kHz. Plot: `docs/response-2026-12-11.png`.

- **Raw Linux, woofers on:** about 20 dB less than Windows at 120–200 Hz, where Waves adds a
  ~+18 dB hump (safe on Windows only because of TI's speaker protection). A strong resonance
  at 600–900 Hz (+12 dB at ~750 Hz), more 400–550 Hz than Windows (Waves scoops it), and
  5–8 dB less above 3 kHz.
- **Why the old preset sounded boomy:** its bass enhancer added harmonics into the
  already-heavy low mids, on top of the boxy 400–900 Hz region. Bass below 200 Hz was not
  excessive.
- **The −8 dBFS sweep clipped the mic at 30–110 Hz** (woofers shaking the chassis), so only
  −20 dBFS is used. Below ~90 Hz, mic readings are background-noise limited (the fan).
- **New preset `easyeffects/XPS 15 Woofers.json`** (EasyEffects 8.1). Chain: equalizer,
  multiband compressor (band below 250 Hz only: −24 dB, 4:1), limiter (+5 in, −1 threshold).
  EQ: input −8 dB; high-pass 100 Hz ×2 (24 dB/oct, protects the woofers); bells +6 @145 Q1.4,
  −7 @460 Q1.8, −5 @780 Q2.5, +3 @1.4k Q2, −6 @3.1k Q2.5, +4.5 @12k Q1; high shelf +3.5 @4.5k.
- **Checked:** a digital loopback sweep (`--capture-sink`, recording the speaker sink's
  monitor) matches the designed EQ within ~2 dB; the high-pass gives −27 dB at 45 Hz.
- **Result:** within ~2 dB of Windows from 200 Hz to 8 kHz. Bass at 130–200 Hz is +5 dB over
  raw, still ~15 dB below Windows on purpose. Treble above 8 kHz is ~5 dB below Waves' lift.
- **Limit:** the tweeter pin (0x14) and the woofer amps get the same DAC (0x02), so there's
  no real crossover: any bass boost also reaches the tweeters.

## Next

- Optional: give pin 0x17 (woofers) its own DAC (0x03) and expose 4 channels, so the tweeters
  can be high-passed and the woofers low-passed separately. That would allow more bass without
  tweeter distortion.
- Upstream: the patch is close to submittable (needs a Signed-off-by and a tested
  resume/headphone path).

## Tools

- `tools/hda.py` — verb / Realtek coef read+write via /dev/snd/hwC0D0 (needs root or the helper)
- `tools/hda_daemon.py` — root helper: `sudo python3 tools/hda_daemon.py`, forwards verbs only
- `tools/tunnel_probe.py` — the (wrong-layout) tunnel probe described above
- `tools/tas2770.py` — read/write/init the woofer amps through the codec's I2C master
- `tools/woofer_test.py` — play a tone and run the amp init (options: pulse, pin overrides)
- `tools/vi_sense.py` — record the amps' V/I-sense feedback through ADC 0x07
- `tools/woofer_measure.py` — mic-based level check (not sensitive enough for quiet tones)
- `tools/woofer_daemon.py` — the fallback service daemon (see "Permanent fix")
- `tools/measure_pw.py` — sweep measurement with pw-play/pw-record in the kit's layout
- `tools/verify_kernel.sh` — check the kernel driver switches the amps on and off
