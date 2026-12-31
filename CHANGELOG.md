# Changelog

## v2.0 — 2026-12-31

- Neue Python-Variante `steam-crash-monitor.py` (nur Standardbibliothek) und
  neuer Standard bei `install.sh`. Die Bash-Version bleibt mit `--bash` verfügbar.
- Erkennung von Spielstarts über den Steam-`reaper` (AppID, Spielname, Proton).
- Live-Kernel-Watcher: NVRM Xid, GPU-Hänger und `BUG:` erzeugen sofort einen
  Zwischen-Report, der beim Spielende durch den Abschluss-Report ersetzt wird.
- Korrelation im exakten Session-Fenster: Kernel-Log, `coredumpctl`,
  Proton-Log und Crashdumps, DXVK/VKD3D `DEVICE_LOST`.
- `nvidia-smi` wird während der Session gesampelt, Xid-Codes werden mit Klartext erklärt.
- Urteil pro Session (wahrscheinlich / möglich / keine Belege), saubere Sessions
  nur in `history.log`.
- Übernimmt das v1.3-Verhalten für `steamwebhelper` (kein Paket, nur Log) und
  das Warten auf `systemd-coredump`.
- Neue Flags: `--no-live`, `--zip-dir`, `--list`. Neue Unit-Datei
  `steam-crash-monitor-v2.service`.
- `uninstall.sh --purge` entfernt zusätzlich Reports und Historie der v2.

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
