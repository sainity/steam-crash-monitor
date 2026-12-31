#!/bin/bash
#
# install.sh — installiert steam-crash-monitor als systemd --user Dienst.
#
#   ./install.sh          Python-Variante v2 (Standard)
#   ./install.sh --bash   Bash-Variante v1.3

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" &>/dev/null && pwd)"
BIN_DIR="$HOME/.local/bin"
UNIT_DIR="$HOME/.config/systemd/user"

variant="python"
case "${1:-}" in
    "")       ;;
    --bash)   variant="bash" ;;
    *)        echo "Unbekannte Option: $1 (erlaubt: --bash)"; exit 1 ;;
esac

echo "Prüfe Abhängigkeiten ($variant)..."
required=(journalctl coredumpctl pgrep)
if [[ "$variant" == "bash" ]]; then required+=(zip); else required+=(python3); fi

missing=()
for cmd in "${required[@]}"; do
    command -v "$cmd" &>/dev/null || missing+=("$cmd")
done

if (( ${#missing[@]} > 0 )); then
    echo "Fehlende Programme: ${missing[*]}"
    echo "Auf Fedora/Nobara installieren mit:"
    echo "  sudo dnf install zip systemd-coredump procps-ng python3"
    exit 1
fi

mkdir -p "$BIN_DIR" "$UNIT_DIR"

# Laufende Variante stoppen, damit keine zwei Monitore parallel laufen
systemctl --user disable --now steam-crash-monitor.service 2>/dev/null || true

if [[ "$variant" == "bash" ]]; then
    cp "$SCRIPT_DIR/steam-crash-monitor.sh" "$BIN_DIR/"
    chmod +x "$BIN_DIR/steam-crash-monitor.sh"
    rm -f "$BIN_DIR/steam-crash-monitor"
    cp "$SCRIPT_DIR/steam-crash-monitor.service" "$UNIT_DIR/"
else
    cp "$SCRIPT_DIR/steam-crash-monitor.py" "$BIN_DIR/steam-crash-monitor"
    chmod +x "$BIN_DIR/steam-crash-monitor"
    rm -f "$BIN_DIR/steam-crash-monitor.sh"
    cp "$SCRIPT_DIR/steam-crash-monitor-v2.service" "$UNIT_DIR/steam-crash-monitor.service"
fi

systemctl --user daemon-reload
systemctl --user enable --now steam-crash-monitor.service

echo
echo "Installiert und gestartet ($variant)."
echo "Status prüfen:   systemctl --user status steam-crash-monitor.service"
echo "Live-Log:        journalctl --user -u steam-crash-monitor -f"
echo "Absturz-Logs landen in: ~/Downloads/steam-crash-*.zip"
if [[ "$variant" == "python" ]]; then
    echo "Historie:        $BIN_DIR/steam-crash-monitor --list"
fi
