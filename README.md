*English | [Deutsch](README.de.md)*

# steam-crash-monitor

A lightweight background service for Linux that watches Steam and any games
launched through it (native or via Proton) and automatically bundles the
relevant logs into a diagnostic package whenever something crashes.

No more manually digging through `journalctl` after a crash — the package is
already waiting for you in `~/Downloads` by the time you're back at the
desktop.

## Why

Steam crashes on Linux can have many causes: GPU driver errors (NVIDIA Xid,
AMD GPU resets), a full disk, corrupted Proton prefixes, out-of-memory kills,
faulty peripherals, and more. The logs that actually explain what happened
(`dmesg`, `journalctl`, coredumps) are often already overwritten or scattered
by the time you go looking for them after the fact. This tool grabs
everything relevant **the moment** the crash happens.

## How it works

Two detection mechanisms run in parallel:

1. **Kernel log watcher** — tails `journalctl -k -f` live and reacts
   immediately to suspicious patterns: NVIDIA Xid errors, GPU hangs,
   segfaults, general protection faults, kernel `BUG:` messages,
   out-of-memory kills.
2. **Process watcher** — tracks the Steam process itself, plus any process
   running under `steamapps/common` (native games and Proton/Wine
   processes). If a tracked process disappears unexpectedly (and it wasn't a
   clean Steam shutdown, see below), a dump is triggered.

Crashes of Steam's UI process `steamwebhelper` are logged to
`~/.local/state/steam-crash-monitor/webhelper-crashes.log` instead of creating
a diagnostic package, because they usually happen on display changes (standby,
lock screen) and are not game problems.

Short-lived Proton helper processes (`d3ddriverquery`, `gldriverquery`,
etc.), a clean regular Steam shutdown, **and** a clean exit of a single game
(detected via Steam's `Game Recording - game stopped` log entry) are all
recognized and will **not** trigger a false alarm.

## What's in the diagnostic package

Every crash produces a ZIP at `~/Downloads/steam-crash-<timestamp>.zip`
containing:

| File | Contents |
|---|---|
| `summary.txt` | Timestamp, trigger reason, uptime, kernel version |
| `dmesg.log` | Last 500 kernel log lines |
| `journal-kernel.log` | Kernel journal from the last 10 minutes |
| `journal-system.log` | Full system journal from the last 10 minutes |
| `coredumps-list.txt` / `coredump-info.txt` | Coredump overview / details, if any exist |
| `processes.txt` | Process list at crash time (sorted by CPU) |
| `nvidia-smi.csv` | GPU temperature, clock speed, power draw (if NVIDIA is present) |
| `steam-logs/` | Steam's own log files (`content_log.txt`, etc.) |

## Variant v2 (Python, default)

`steam-crash-monitor.py` is the new default implementation. It is stdlib-only
Python and replaces the Bash script as the installed service. The Bash version
stays available via `./install.sh --bash`.

Differences to the Bash version:

- Recognizes game starts via Steam's `reaper … AppId=` process, so it knows the
  AppID, the game name (from `appmanifest_*.acf`) and whether Proton is used.
- Samples `nvidia-smi` every 5 s during a session.
- Live kernel watcher: NVRM Xid, GPU hangs and `BUG:` trigger an interim report
  immediately, even while a frozen game is still running. The final report
  replaces it when the game exits.
- Correlates kernel log, `coredumpctl`, Proton logs and crash dumps within the
  exact session window instead of the last 10 minutes.
- Verdict per session: *crash likely / possible / no evidence*. Clean sessions
  only land in `history.log` (`steam-crash-monitor --list`).
- Same `steamwebhelper` handling as v1.3.

Limitation: the game's exit code is not available, since `reaper` is a child of
Steam. The verdict is therefore based on evidence in the logs.

Reports: `~/Downloads/steam-crash-*.zip`, the folder also stays in
`~/.local/share/steam-crash-monitor/reports/`.

Proton logs are only written if you set them per game in the Steam launch options:
```
PROTON_LOG=1 PROTON_LOG_DIR=$HOME/proton-logs PROTON_CRASH_REPORT_DIR=$HOME/proton-logs/crash %command%
```

Flags for the Python version (put them in `ExecStart=` of the unit file):
`--poll`, `--grace`, `--sample`, `--keep-clean`, `--no-live`, `--no-umu`, `--zip-dir`.

## Requirements

- systemd (default on most distributions)
- `journalctl` (systemd-journal)
- `coredumpctl` (package `systemd-coredump`)
- `zip`
- Optional: `nvidia-smi` for GPU telemetry, `notify-send` for desktop notifications

On Fedora / Nobara / Bazzite:
```bash
sudo dnf install zip systemd-coredump procps-ng
```

On Debian / Ubuntu / Pop!_OS:
```bash
sudo apt install zip systemd-coredump procps
```

On Arch / CachyOS:
```bash
sudo pacman -S zip systemd
```

Coredumps should be enabled (this is the default on most distros). Check with:
```bash
cat /proc/sys/kernel/core_pattern
# should point to systemd-coredump
```

## Installation

```bash
git clone https://github.com/sainity/steam-crash-monitor.git
cd steam-crash-monitor
./install.sh
```

The script checks dependencies, copies the monitor to `~/.local/bin`, sets
up the systemd `--user` service, and starts it right away. From then on it
runs automatically on every login.

### Manual installation

```bash
mkdir -p ~/.local/bin ~/.config/systemd/user
cp steam-crash-monitor.sh ~/.local/bin/
chmod +x ~/.local/bin/steam-crash-monitor.sh
cp steam-crash-monitor.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now steam-crash-monitor.service
```

## Usage

Check status:
```bash
systemctl --user status steam-crash-monitor.service
```

Follow what the monitor is doing live:
```bash
journalctl --user -u steam-crash-monitor -f
```

After a crash, the package is simply sitting in `~/Downloads/`. Unzip it and
check `summary.txt` and `dmesg.log` first.

## Configuration

A few variables at the top of `steam-crash-monitor.sh` can be adjusted:

```bash
DOWNLOAD_DIR="$HOME/Downloads"   # Output directory for diagnostic packages
DEBOUNCE_SECONDS=60              # Minimum gap between two dumps
POLL_INTERVAL=2                  # Seconds between process checks
LOOKBACK="10min"                 # Time window for journal excerpts
MIN_RUNTIME_BEFORE_CRASH=20      # Minimum runtime (s) before a terminated
                                  # process counts as a crash
COREDUMP_WAIT_MAX=20             # Max. seconds to wait for systemd-coredump
WEBHELPER_LOG="$HOME/.local/state/steam-crash-monitor/webhelper-crashes.log"
                                 # Log file for steamwebhelper crashes
EXCLUDE_PATTERN='...'            # Regex of known short-lived helper processes
```

After making changes: `systemctl --user restart steam-crash-monitor.service`.

## Uninstallation

```bash
./uninstall.sh
```

Or manually:
```bash
systemctl --user disable --now steam-crash-monitor.service
rm ~/.local/bin/steam-crash-monitor.sh
rm ~/.config/systemd/user/steam-crash-monitor.service
systemctl --user daemon-reload
```

Any diagnostic packages already saved in `~/Downloads` are left untouched.

## Known limitations

- The process watcher identifies crash candidates heuristically (a process
  under `steamapps/common` disappears without a clean Steam shutdown). In
  rare cases this can also trigger on very short, intentional game restarts
  — `MIN_RUNTIME_BEFORE_CRASH` and `DEBOUNCE_SECONDS` help mitigate that.
- GPU telemetry (`nvidia-smi.csv`) currently only works for NVIDIA. AMD
  support (e.g. via `rocm-smi`) would be a natural extension — pull requests
  welcome.

## License

MIT, see [LICENSE](LICENSE).

## Changelog

See [CHANGELOG.md](CHANGELOG.md).
