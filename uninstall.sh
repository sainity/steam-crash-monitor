#!/bin/bash
#
# uninstall.sh — entfernt steam-crash-monitor wieder vollständig.

set -uo pipefail

BIN_DIR="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"

systemctl --user disable --now steam-crash-monitor.service 2>/dev/null

rm -f "$BIN_DIR/steam-crash-monitor.sh"
rm -f "$UNIT_DIR/steam-crash-monitor.service"

systemctl --user daemon-reload

echo "steam-crash-monitor wurde deinstalliert."
echo "Bereits gespeicherte Logs in ~/Downloads/steam-crash-*.zip bleiben erhalten."
