#!/bin/bash
#
# steam-crash-monitor.sh  (v1.3)
#
# Überwacht Steam und darüber gestartete Spiele im Hintergrund.
# Bei einem Absturz (unerwartet beendeter Prozess ODER verdächtiger
# Kernel-Log-Eintrag wie ein NVIDIA-Xid-Fehler oder Segfault) wird ein
# Diagnose-Paket als ZIP in ~/Downloads abgelegt.
#
# Abstürze des Steam-UI-Prozesses "steamwebhelper" werden NICHT als
# Diagnose-Paket abgelegt, sondern nur in einer Log-Datei vermerkt.
#
# Installation: siehe README.md im selben Verzeichnis.

set -uo pipefail

DOWNLOAD_DIR="$HOME/Downloads"
LOG_PREFIX="steam-crash"
DEBOUNCE_SECONDS=60     # verhindert doppelte Dumps innerhalb kurzer Zeit
POLL_INTERVAL=2         # Sekunden zwischen Prozess-Checks
LOOKBACK="10min"        # Zeitraum für Journal-Auszüge
COREDUMP_WAIT_MAX=20    # max. Sekunden, auf systemd-coredump zu warten
WEBHELPER_LOG="$HOME/.local/state/steam-crash-monitor/webhelper-crashes.log"

mkdir -p "$DOWNLOAD_DIR" "$(dirname "$WEBHELPER_LOG")"

last_dump_time=0

# Wartet, bis systemd-coredump einen eingehenden Dump fertig geschrieben hat.
# Ohne Wartezeit fehlen die Coredump-Details im Paket (siehe Absturz 29.12.).
wait_for_coredumps() {
    sleep 3
    local waited=0
    while pgrep -x systemd-coredump &>/dev/null || pgrep -f drkonqi-coredump-processor &>/dev/null; do
        (( waited >= COREDUMP_WAIT_MAX )) && break
        sleep 1
        waited=$(( waited + 1 ))
    done
}

# Vermerkt einen steamwebhelper-Absturz in der Log-Datei, ohne ZIP zu erzeugen.
log_webhelper_crash() {
    local line="$1"
    printf '%s | %s\n' "$(date '+%Y-%m-%d %H:%M:%S')" "$line" >> "$WEBHELPER_LOG"
}

dump_logs() {
    local reason="$1"
    local now_epoch
    now_epoch=$(date +%s)

    if (( now_epoch - last_dump_time < DEBOUNCE_SECONDS )); then
        return
    fi
    last_dump_time=$now_epoch

    local ts outdir target
    ts=$(date +%Y%m%d-%H%M%S)
    outdir=$(mktemp -d)
    target="$outdir/${LOG_PREFIX}-${ts}"
    mkdir -p "$target"

    {
        echo "=== Steam Crash Monitor ==="
        echo "Zeitpunkt: $(date)"
        echo "Auslöser: $reason"
        echo
        echo "=== Uptime / Load ==="
        uptime
        echo
        echo "=== Kernel-Version ==="
        uname -a
    } > "$target/summary.txt"

    # Auf systemd-coredump warten, damit der Dump vollständig ist
    wait_for_coredumps

    dmesg -T 2>/dev/null | tail -n 500 > "$target/dmesg.log"
    journalctl -k --since "-${LOOKBACK}" --no-pager > "$target/journal-kernel.log" 2>/dev/null
    journalctl --since "-${LOOKBACK}" --no-pager > "$target/journal-system.log" 2>/dev/null
    coredumpctl list --since "-${LOOKBACK}" --no-pager > "$target/coredumps-list.txt" 2>/dev/null

    # Details zum jüngsten Coredump (falls vorhanden) mitnehmen
    local latest_coredump
    latest_coredump=$(coredumpctl list --since "-${LOOKBACK}" --no-pager 2>/dev/null \
        | tail -n +2 | tail -1 | awk '{print $NF}')
    if [[ -n "${latest_coredump:-}" ]]; then
        coredumpctl info "$latest_coredump" --no-pager > "$target/coredump-info.txt" 2>/dev/null
    fi

    ps aux --sort=-%cpu > "$target/processes.txt" 2>/dev/null

    if command -v nvidia-smi &>/dev/null; then
        nvidia-smi --query-gpu=timestamp,temperature.gpu,power.draw,clocks.sm,memory.used \
            --format=csv > "$target/nvidia-smi.csv" 2>/dev/null
    fi

    # Steams eigene Logs mitnehmen (zwei mögliche Pfade je nach Installationsart)
    for steam_logs in "$HOME/.steam/steam/logs" "$HOME/.local/share/Steam/logs"; do
        if [[ -d "$steam_logs" ]]; then
            mkdir -p "$target/steam-logs"
            cp -r "$steam_logs"/*.txt "$target/steam-logs/" 2>/dev/null
        fi
    done

    # Als ZIP in Downloads ablegen
    if command -v zip &>/dev/null; then
        (cd "$outdir" && zip -qr "$DOWNLOAD_DIR/${LOG_PREFIX}-${ts}.zip" "${LOG_PREFIX}-${ts}")
        echo "Logs gespeichert: $DOWNLOAD_DIR/${LOG_PREFIX}-${ts}.zip"
    else
        cp -r "$target" "$DOWNLOAD_DIR/"
        echo "Logs gespeichert (unkomprimiert, 'zip' fehlt): $DOWNLOAD_DIR/${LOG_PREFIX}-${ts}"
    fi
    rm -rf "$outdir"

    command -v notify-send &>/dev/null && \
        notify-send "Steam Crash Monitor" "Absturz erkannt, Logs gespeichert." 2>/dev/null
}

# --- Kernel-Log-Watcher: reagiert live auf verdächtige Einträge ---
watch_kernel_log() {
    journalctl -k -f -o cat --since "now" 2>/dev/null | while IFS= read -r line; do
        if [[ "$line" =~ steamwebhelper.*segfault ]]; then
            # UI-Prozess von Steam: nur vermerken, kein Diagnose-Paket
            log_webhelper_crash "$line"
        elif [[ "$line" =~ (Xid|GPU\ has\ fallen|ring.*timeout|nvidia-drm|segfault|general\ protection\ fault|BUG:|Out\ of\ memory) ]]; then
            dump_logs "Kernel-Log: $line"
        fi
    done
}

watch_kernel_log &
KERNEL_WATCHER_PID=$!

cleanup() {
    kill "$KERNEL_WATCHER_PID" 2>/dev/null
    exit 0
}
trap cleanup SIGTERM SIGINT

# --- Prozess-Watcher: erkennt unerwartet beendete Prozesse ---
# Bekannte kurzlebige Proton/Steam-Hilfsprozesse, die absichtlich nach
# Sekundenbruchteilen enden und KEIN Absturz sind:
EXCLUDE_PATTERN='d3ddriverquery|gldriverquery|vulkandriverquery|dxvk-cache|protontricks|iscriptevaluator|createdump'

# Ein Prozess muss mindestens so lange gelaufen sein (Sekunden), bevor sein
# Verschwinden als potenzieller Absturz gewertet wird:
MIN_RUNTIME_BEFORE_CRASH=20

declare -A tracked_pids       # PID -> Kommandozeile
declare -A tracked_start_ts   # PID -> Startzeitpunkt (epoch), als wir ihn zuerst sahen
steam_was_running=0

get_steam_pid() { pgrep -x steam | head -1; }
get_game_pids() { pgrep -f "steamapps/common" 2>/dev/null; }

# Prüft, ob Steam sich in den letzten Sekunden sauber selbst beendet hat
# (erkennbar an der "Shutdown"-Zeile, die Steam beim regulären Beenden loggt).
# Gibt 0 (wahr) zurück, wenn ein sauberer Shutdown gefunden wurde.
was_clean_steam_shutdown() {
    journalctl --since "-15sec" --no-pager 2>/dev/null \
        | grep -qE 'steam(\[[0-9]+\])?:.*\bShutdown\b'
}

# Prüft, ob Steam in den letzten Sekunden ein einzelnes Spiel sauber als
# beendet erkannt hat ("Game Recording - game stopped"). Das deckt den Fall
# ab, dass nur das Spiel geschlossen wurde, Steam selbst aber weiterläuft.
was_clean_game_stop() {
    journalctl --since "-15sec" --no-pager 2>/dev/null \
        | grep -qE 'Game Recording - game stopped'
}

while true; do
    steam_pid=$(get_steam_pid)
    if [[ -n "$steam_pid" ]]; then
        steam_was_running=1
    elif [[ "$steam_was_running" -eq 1 ]]; then
        if was_clean_steam_shutdown; then
            : # normales Beenden, kein Dump nötig
        else
            dump_logs "Steam-Prozess unerwartet beendet"
        fi
        steam_was_running=0
    fi

    now_ts=$(date +%s)
    for pid in $(get_game_pids); do
        if [[ -z "${tracked_pids[$pid]:-}" ]]; then
            cmdline=$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null)
            if [[ "$cmdline" =~ $EXCLUDE_PATTERN ]]; then
                continue   # bekannter Kurzprozess, nicht überwachen
            fi
            tracked_pids[$pid]="$cmdline"
            tracked_start_ts[$pid]=$now_ts
        fi
    done

    for pid in "${!tracked_pids[@]}"; do
        if ! kill -0 "$pid" 2>/dev/null; then
            runtime=$(( now_ts - ${tracked_start_ts[$pid]:-$now_ts} ))
            if (( runtime >= MIN_RUNTIME_BEFORE_CRASH )) && ! was_clean_steam_shutdown && ! was_clean_game_stop; then
                dump_logs "Spiel-Prozess beendet nach ${runtime}s (PID $pid): ${tracked_pids[$pid]}"
            fi
            unset 'tracked_pids[$pid]'
            unset 'tracked_start_ts[$pid]'
        fi
    done

    sleep "$POLL_INTERVAL"
done
