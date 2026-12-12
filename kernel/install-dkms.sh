#!/bin/sh
# Build, sign and install the patched snd-hda-codec-alc269 through DKMS.
# Run from the repo root: sudo sh kernel/install-dkms.sh
set -eu
cd "$(dirname "$0")"
NAME=xps-woofers VER=1.0 KVER=$(uname -r)
SRC=/usr/src/$NAME-$VER

if dkms status -m $NAME -v $VER | grep -q .; then
    dkms remove -m $NAME -v $VER --all
fi
rm -rf "$SRC"
install -d "$SRC"
cp -r src/sound "$SRC/"
install -m 644 dkms.conf alc289-dell-tas2770.patch "$SRC/"
dkms install -m $NAME -v $VER -k "$KVER"
modinfo -k "$KVER" -n snd_hda_codec_alc269

# Secure Boot: the firmware must trust the key DKMS signed the module with. On Ubuntu, DKMS
# creates it on first use (update-secureboot-policy) and normally queues it for enrollment itself.
CERT=/var/lib/shim-signed/mok/MOK.der
if mokutil --sb-state 2>/dev/null | grep -q enabled; then
    FP=$(openssl x509 -inform der -in "$CERT" -noout -fingerprint -sha1 | cut -d= -f2 | tr 'A-F' 'a-f')
    if mokutil --test-key "$CERT" | grep -q 'already enrolled'; then
        echo "Signing key already enrolled: reboot to load the new module."
    elif mokutil --list-new 2>/dev/null | tr 'A-F' 'a-f' | grep -q "$FP"; then
        echo "Signing key queued for enrollment: reboot and confirm it on the blue MOK screen."
    else
        echo
        echo "Secure Boot is on: queueing the DKMS signing key $CERT for enrollment."
        echo "Pick a one-time password now; you type it once more on the blue MOK screen at the next boot."
        mokutil --import "$CERT"
    fi
    echo "At the next boot: 'Enroll MOK' -> 'Continue' -> 'Yes' -> password -> 'Reboot'."
fi
