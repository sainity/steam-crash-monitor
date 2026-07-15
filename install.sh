#!/bin/bash
#
# install.sh — installiert steam-crash-monitor als systemd --user Dienst.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &>/dev/null && pwd)"
BIN_DIR="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"

echo "Prüfe Abhängigkeiten..."
missing=()
for cmd in journalctl coredumpctl pgrep zip; do
    command -v "$cmd" &>/dev/null || missing+=("$cmd")
done

if (( ${#missing[@]} > 0 )); then
    echo "Fehlende Programme: ${missing[*]}"
    echo "Auf Fedora/Nobara installieren mit:"
    echo "  sudo dnf install zip systemd-coredump procps-ng"
    exit 1
fi

mkdir -p "$BIN_DIR" "$UNIT_DIR"

cp "$SCRIPT_DIR/steam-crash-monitor.sh" "$BIN_DIR/"
chmod +x "$BIN_DIR/steam-crash-monitor.sh"

cp "$SCRIPT_DIR/steam-crash-monitor.service" "$UNIT_DIR/"

systemctl --user daemon-reload
systemctl --user enable --now steam-crash-monitor.service

echo
echo "Installiert und gestartet."
echo "Status prüfen:   systemctl --user status steam-crash-monitor.service"
echo "Live-Log:        journalctl --user -u steam-crash-monitor -f"
echo "Absturz-Logs landen in: ~/Downloads/steam-crash-*.zip"
