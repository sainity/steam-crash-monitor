# Changelog

## v1.2 — 2026-08-03

- Erkennt jetzt auch das saubere Beenden eines einzelnen Spiels (Steams
  `Game Recording - game stopped`-Log-Eintrag), nicht nur das Beenden von
  Steam selbst. Verhindert Fehlalarme, wenn ein Spiel regulär geschlossen
  wird, während Steam weiterläuft.

## v1.1 — 2026-07-15

- Erkennung eines sauberen, regulären Steam-Beendens (`Shutdown`-Log-Eintrag)
  hinzugefügt, um Fehlalarme beim normalen Schließen von Steam zu vermeiden.

## v1.0 — 2026-07-13

- Erste Version: Kernel-Log-Watcher (Xid, Segfault, OOM, GPU-Hänger) und
  Prozess-Watcher für Steam und `steamapps/common`.
- Ausschluss kurzlebiger Proton-Hilfsprozesse (`d3ddriverquery`,
  `gldriverquery` etc.).
- Mindestlaufzeit vor Absturzwertung, um Fehlalarme bei kurzen
  Prüfprozessen zu vermeiden.
- `install.sh` / `uninstall.sh` für systemd `--user` Dienst.
