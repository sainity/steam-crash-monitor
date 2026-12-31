*[English](README.md) | Deutsch*

# steam-crash-monitor

Ein leichtgewichtiger Hintergrunddienst für Linux, der Steam und darüber
gestartete Spiele (nativ oder via Proton) überwacht und bei einem Absturz
automatisch ein Diagnose-Paket mit den relevanten Logs erstellt.

Kein manuelles `journalctl`-Wühlen mehr nach einem Absturz — das Paket liegt
schon fertig in `~/Downloads`, wenn du zurück zum Desktop bist.

## Warum

Steam-Abstürze unter Linux können viele Ursachen haben: GPU-Treiberfehler
(NVIDIA Xid, AMD GPU-Reset), volle Festplatte, korrupte Proton-Prefixe,
Out-of-Memory-Kills, fehlerhafte Peripheriegeräte und mehr. Die
aussagekräftigen Logs (`dmesg`, `journalctl`, Coredumps) sind aber oft schon
überschrieben oder verstreut, wenn man nach dem Absturz danach sucht. Dieses
Tool schnappt sich alles Relevante **sofort**, wenn der Absturz passiert.

## Funktionsweise

Zwei parallele Erkennungsmechanismen:

1. **Kernel-Log-Watcher** — beobachtet `journalctl -k -f` live und reagiert
   sofort auf verdächtige Muster: NVIDIA-Xid-Fehler, GPU-Hänger,
   Segfaults, General-Protection-Faults, Kernel-`BUG:`-Meldungen,
   Out-of-Memory-Kills.
2. **Prozess-Watcher** — verfolgt den Steam-Prozess sowie alle Prozesse, die
   unter `steamapps/common` laufen (native Spiele und Proton/Wine-Prozesse).
   Verschwindet ein überwachter Prozess unerwartet (und war kein sauberes
   Steam-Beenden, s.u.), wird ein Dump ausgelöst.

Abstürze des Steam-UI-Prozesses `steamwebhelper` werden **nicht** als
Diagnose-Paket abgelegt, sondern nur in
`~/.local/state/steam-crash-monitor/webhelper-crashes.log` vermerkt. Sie
passieren meist bei Display-Wechseln (Standby, Sperrbildschirm) und sind kein
Spielproblem.

Kurzlebige Proton-Hilfsprozesse (`d3ddriverquery`, `gldriverquery` etc.), ein
sauberes, reguläres Beenden von Steam **und** ein sauberes Beenden eines
einzelnen Spiels (erkannt an Steams `Game Recording - game stopped`-Eintrag)
werden erkannt und lösen **keinen** Fehlalarm aus.

## Was landet im Diagnose-Paket

Jeder Absturz erzeugt ein ZIP unter `~/Downloads/steam-crash-<timestamp>.zip`
mit:

| Datei | Inhalt |
|---|---|
| `summary.txt` | Zeitpunkt, Auslöser, Uptime, Kernel-Version |
| `dmesg.log` | Letzte 500 Kernel-Zeilen |
| `journal-kernel.log` | Kernel-Journal der letzten 10 Minuten |
| `journal-system.log` | Vollständiges System-Journal der letzten 10 Minuten |
| `coredumps-list.txt` / `coredump-info.txt` | Coredump-Übersicht bzw. Details, falls vorhanden |
| `processes.txt` | Prozessliste zum Absturzzeitpunkt (nach CPU sortiert) |
| `nvidia-smi.csv` | GPU-Temperatur, Takt, Leistungsaufnahme (falls NVIDIA vorhanden) |
| `steam-logs/` | Steams eigene Logdateien (`content_log.txt` etc.) |

## Variante v2 (Python, Standard)

`steam-crash-monitor.py` ist die neue Standardvariante. Sie ist reines Python
(nur Standardbibliothek) und ersetzt das Bash-Skript als installierten Dienst.
Die Bash-Version bleibt über `./install.sh --bash` verfügbar.

Unterschiede zur Bash-Version:

- Erkennt Spielstarts über den Steam-Prozess `reaper … AppId=`, kennt also AppID,
  Spielnamen (aus `appmanifest_*.acf`) und ob Proton genutzt wird.
- Sampelt während einer Session alle 5 s `nvidia-smi`.
- Live-Kernel-Watcher: NVRM Xid, GPU-Hänger und `BUG:` erzeugen sofort einen
  Zwischen-Report, auch wenn ein eingefrorenes Spiel noch läuft. Beim Spielende
  ersetzt der Abschluss-Report den Zwischen-Report.
- Korrelation von Kernel-Log, `coredumpctl`, Proton-Logs und Crashdumps im exakten
  Session-Fenster statt der letzten 10 Minuten.
- Urteil pro Session: *Absturz wahrscheinlich / möglich / keine Belege*. Saubere
  Sessions landen nur in `history.log` (`steam-crash-monitor --list`).
- Dieselbe `steamwebhelper`-Behandlung wie in v1.3.

Grenze: Der Exit-Code des Spiels ist nicht verfügbar, weil `reaper` ein Kind von
Steam ist. Das Urteil beruht daher auf Belegen in den Logs.

Reports: `~/Downloads/steam-crash-*.zip`, der Ordner bleibt zusätzlich unter
`~/.local/share/steam-crash-monitor/reports/` erhalten.

Proton-Logs entstehen nur, wenn du sie pro Spiel in den Steam-Startoptionen setzt:
```
PROTON_LOG=1 PROTON_LOG_DIR=$HOME/proton-logs PROTON_CRASH_REPORT_DIR=$HOME/proton-logs/crash %command%
```

Optionen der Python-Version (in `ExecStart=` der Unit-Datei eintragen):
`--poll`, `--grace`, `--sample`, `--keep-clean`, `--no-live`, `--no-umu`, `--zip-dir`.

## Voraussetzungen

- systemd (Standard auf den meisten Distributionen)
- `journalctl` (systemd-journal)
- `coredumpctl` (Paket `systemd-coredump`)
- `zip`
- Optional: `nvidia-smi` für GPU-Telemetrie, `notify-send` für Desktop-Benachrichtigungen

Auf Fedora / Nobara / Bazzite:
```bash
sudo dnf install zip systemd-coredump procps-ng
```

Auf Debian / Ubuntu / Pop!_OS:
```bash
sudo apt install zip systemd-coredump procps
```

Auf Arch / CachyOS:
```bash
sudo pacman -S zip systemd
```

Coredumps sollten aktiviert sein (auf den meisten Distros Standard). Prüfen:
```bash
cat /proc/sys/kernel/core_pattern
# sollte auf systemd-coredump verweisen
```

## Installation

```bash
git clone https://github.com/<dein-username>/steam-crash-monitor.git
cd steam-crash-monitor
./install.sh
```

Das Skript prüft die Abhängigkeiten, kopiert den Monitor nach
`~/.local/bin`, richtet den systemd-`--user`-Dienst ein und startet ihn
sofort. Der Dienst läuft ab dann bei jedem Login automatisch mit.

### Manuelle Installation

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user
cp steam-crash-monitor.sh ~/.local/bin/
chmod +x ~/.local/bin/steam-crash-monitor.sh
cp steam-crash-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now steam-crash-monitor.service
```

## Nutzung

Status prüfen:
```bash
systemctl --user status steam-crash-monitor.service
```

Live mitverfolgen, was der Monitor tut:
```bash
journalctl --user -u steam-crash-monitor -f
```

Nach einem Absturz liegt das Paket einfach in `~/Downloads/`. Öffnen, ZIP
entpacken, `summary.txt` und `dmesg.log` zuerst anschauen.

## Konfiguration

Ein paar Variablen am Kopf von `steam-crash-monitor.sh` lassen sich anpassen:

```bash
DOWNLOAD_DIR="$HOME/Downloads"   # Zielordner für die Diagnose-Pakete
DEBOUNCE_SECONDS=60              # Mindestabstand zwischen zwei Dumps
POLL_INTERVAL=2                  # Sekunden zwischen Prozess-Checks
LOOKBACK="10min"                 # Zeitraum für Journal-Auszüge
MIN_RUNTIME_BEFORE_CRASH=20      # Mindestlaufzeit (s), bevor ein beendeter
                                  # Prozess als Absturz gilt
COREDUMP_WAIT_MAX=20             # Max. Sekunden, auf systemd-coredump zu warten
WEBHELPER_LOG="$HOME/.local/state/steam-crash-monitor/webhelper-crashes.log"
                                 # Logdatei für steamwebhelper-Abstürze
EXCLUDE_PATTERN='...'            # Regex bekannter kurzlebiger Hilfsprozesse
```

Nach Änderungen: `systemctl --user restart steam-crash-monitor.service`.

## Deinstallation

```bash
./uninstall.sh
```

Oder manuell:
```bash
systemctl --user disable --now steam-crash-monitor.service
rm ~/.local/bin/steam-crash-monitor.sh
rm ~/.config/systemd/user/steam-crash-monitor.service
systemctl --user daemon-reload
```

Bereits erstellte Logs in `~/Downloads` bleiben davon unberührt.

## Bekannte Grenzen

- Der Prozess-Watcher erkennt Absturz-Kandidaten heuristisch (Prozess unter
  `steamapps/common` verschwindet ohne sauberes Steam-Beenden). Das kann in
  seltenen Fällen auch bei sehr kurzen, absichtlichen Spiel-Neustarts
  anschlagen — dagegen hilft `MIN_RUNTIME_BEFORE_CRASH` und `DEBOUNCE_SECONDS`.
- GPU-Telemetrie (`nvidia-smi.csv`) funktioniert aktuell nur für NVIDIA.
  AMD-Unterstützung (z. B. via `rocm-smi`) ist als Erweiterung denkbar —
  Pull Requests willkommen.

## Lizenz

MIT, siehe [LICENSE](LICENSE).

## Changelog

Siehe [CHANGELOG.md](CHANGELOG.md).
