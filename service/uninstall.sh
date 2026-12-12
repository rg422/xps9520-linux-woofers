#!/bin/sh
# Remove the xps-woofers service and mute the amps. Run: sudo sh service/uninstall.sh
set -eu
systemctl disable --now xps-woofers.service 2>/dev/null || true
python3 -I /usr/local/lib/xps-woofers/tas2770.py mute 2>/dev/null || true
rm -f /etc/systemd/system/xps-woofers.service
rm -rf /usr/local/lib/xps-woofers
systemctl daemon-reload
echo "xps-woofers removed"
