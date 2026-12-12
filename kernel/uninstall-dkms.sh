#!/bin/sh
# Remove the patched module; the distribution's driver is used again after a reboot.
# Run: sudo sh kernel/uninstall-dkms.sh
set -eu
dkms remove -m xps-woofers -v 1.0 --all || true
rm -rf /usr/src/xps-woofers-1.0
depmod -a
echo "Removed. Reboot to go back to the stock snd-hda-codec-alc269 (the xps-woofers service takes over again)."
