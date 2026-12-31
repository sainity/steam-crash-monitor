# Changelog

## v1.3 — 2026-12-31

- Abstürze des Steam-UI-Prozesses `steamwebhelper` erzeugen kein
  Diagnose-Paket mehr. Sie werden nur in
  `~/.local/state/steam-crash-monitor/webhelper-crashes.log` vermerkt.
  Hintergrund: Diese Abstürze passieren bei Display-Wechseln (Standby,
  Sperrbildschirm) und sind kein Spielproblem.
- Vor dem Sammeln der Coredump-Details wird auf `systemd-coredump` gewartet
  (max. 20 s). Dadurch sind Coredump-Infos im Paket vollständig.
- Neue Konfigurationsvariablen: `COREDUMP_WAIT_MAX`, `WEBHELPER_LOG`.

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
