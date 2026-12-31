#!/bin/bash
#
# uninstall.sh — entfernt steam-crash-monitor wieder vollständig (Bash und Python).
#
#   ./uninstall.sh           Dienst und Programm entfernen
#   ./uninstall.sh --purge   zusätzlich v2-Reports und Historie löschen

set -uo pipefail

BIN_DIR="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"
DATA_DIR="${SCM_DATA_DIR:-$HOME/.local/share/steam-crash-monitor}"

systemctl --user disable --now steam-crash-monitor.service 2>/dev/null

rm -f "$BIN_DIR/steam-crash-monitor.sh" "$BIN_DIR/steam-crash-monitor"
rm -f "$UNIT_DIR/steam-crash-monitor.service"

systemctl --user daemon-reload

if [[ "${1:-}" == "--purge" ]]; then
    rm -rf "$DATA_DIR"
    echo "Reports und Historie gelöscht."
fi

echo "steam-crash-monitor wurde deinstalliert."
echo "Bereits gespeicherte Logs in ~/Downloads/steam-crash-*.zip bleiben erhalten."
