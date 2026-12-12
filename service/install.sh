#!/bin/sh
# Install the xps-woofers service. Run from the repo root: sudo sh service/install.sh
set -eu
cd "$(dirname "$0")/.."
install -d -m 755 /usr/local/lib/xps-woofers
install -m 644 tools/hda.py tools/tas2770.py tools/woofer_daemon.py /usr/local/lib/xps-woofers/
printf 'Installed from %s (xps9520-linux-woofers). See NOTES.md there.\n' "$(pwd)" > /usr/local/lib/xps-woofers/README
install -m 644 service/xps-woofers.service /etc/systemd/system/xps-woofers.service
systemctl daemon-reload
systemctl enable xps-woofers.service
systemctl restart xps-woofers.service
systemctl --no-pager status xps-woofers.service | head -12
