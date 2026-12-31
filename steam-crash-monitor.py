#!/usr/bin/env python3
"""
steam-crash-monitor v2 - Steam/Proton Crash Monitor (nur Python-Stdlib)

Ablauf:
  1. Erkennt gestartete Steam-Spiele (reaper "SteamLaunch AppId=...") und
     optional umu-run/Faugus-Spiele, ermittelt AppID, Spielname, Proton.
  2. Sampelt waehrend der Session nvidia-smi (Ringpuffer, letzte ~5 Min).
  3. LIVE: Ein Kernel-Watcher (journalctl -k -f) loest bei NVRM Xid, GPU-Hang,
     "fell off the bus", BUG: sofort einen Zwischen-Report aus - auch wenn das
     Spiel eingefroren ist und noch laeuft. Segfault/GPF/OOM nur waehrend einer
     Session.
  4. Beim Beenden: kurze Wartezeit, dann Korrelation im Zeitfenster
     [Start .. Ende+Grace] aus Kernel-Log, coredumpctl, Proton-Log/-Crashdumps,
     DXVK/VKD3D "DEVICE_LOST" usw. Der Abschluss-Report ueberschreibt den
     Live-Report derselben Session.
  5. Bei Verdacht: Report-Ordner + ZIP in ~/Downloads + Desktop-Benachrichtigung.
     Saubere Sessions landen nur als Einzeiler in history.log.

Grenze: Der Exit-Code des Spiels ist nicht verfuegbar (reaper ist ein Kind von
Steam, nicht von diesem Dienst). Der Verdacht stuetzt sich daher auf Belege
(Xid, Coredump, Signale in Logs), nicht auf den Exit-Status.
"""
import argparse
import collections
import datetime as dt
import copy
import os
import queue
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

HOME = Path.home()
DATA_DIR = Path(os.environ.get("SCM_DATA_DIR", HOME / ".local/share/steam-crash-monitor"))
REPORT_DIR = DATA_DIR / "reports"
DOWNLOAD_DIR = Path(os.environ.get("SCM_DOWNLOAD_DIR", HOME / "Downloads"))
WEBHELPER_LOG = Path(os.environ.get("SCM_WEBHELPER_LOG",
                     HOME / ".local/state/steam-crash-monitor/webhelper-crashes.log"))
COREDUMP_WAIT_MAX = 20  # s, wie in v1.3 (Bash)
STEAM_ROOTS = [
    HOME / ".local/share/Steam",
    HOME / ".steam/steam",
    HOME / ".var/app/com.valvesoftware.Steam/.local/share/Steam",
]

POLL = 2.0            # Sekunden zwischen /proc-Scans
GRACE = 6             # Sekunden nach Spielende, bis Logs geflusht sind
NEAR_END = 30         # Belege in den letzten N Sekunden gelten als "nahe am Ende"
MAX_LOG_LINES = 20000
LIVE_SETTLE = 3       # Sekunden Wartezeit nach einem Kernel-Ereignis (Kaskaden sammeln)
LIVE_MIN_INTERVAL = 15  # Mindestabstand zwischen Live-Reports einer Session
IDLE_LOOKBACK = 600   # Rueckblick (s), wenn kein Spiel aktiv ist
IDLE_DEBOUNCE = 60

XID_HINTS = {
    13: "Graphics Engine Exception (oft Shader/Treiber/OC-Instabilitaet)",
    31: "GPU MMU Page Fault (Speicherzugriffsfehler, Treiber/Spiel/VRAM-OC)",
    32: "Invalid/corrupted push buffer",
    43: "GPU stoppte Verarbeitung (Kontext beendet)",
    45: "Preemptive Removal (Folge eines anderen Fehlers)",
    48: "Double-Bit ECC Error",
    61: "Interner Microcontroller-Fehler",
    62: "Interner Microcontroller-Halt",
    69: "Graphics Engine Class Error",
    79: "GPU fell off the bus (Hardware/Strom/PCIe)",
    109: "Context Switch Timeout (typisch: Hang, zu aggressives OC/UV)",
    119: "GSP RPC Timeout",
    120: "GSP Error",
}

KERNEL_ALWAYS = re.compile(r"NVRM: Xid|fallen off the bus|fell off the bus|ring [\w.]+ timeout|BUG:|i915.*GPU HANG")
KERNEL_STEAM_ONLY = re.compile(r"segfault at|general protection fault|Out of memory|oom-kill:")
XID_RE = re.compile(r"NVRM: Xid \(PCI:([^)]*)\): (\d+)")
KERNEL_PATTERNS = [
    ("segfault", re.compile(r"segfault at|general protection fault|traps: .* trap invalid opcode", re.I)),
    ("oom", re.compile(r"Out of memory|oom-kill|oom_reaper|Killed process", re.I)),
    ("gpu-reset", re.compile(r"amdgpu.*(ring .* timeout|GPU reset|gpu hang)|i915.*GPU HANG|fell off the bus", re.I)),
]
PROTON_PATTERNS = re.compile(
    r"Unhandled exception|Unhandled page fault|wine: Unhandled|Assertion failed|"
    r"VK_ERROR_DEVICE_LOST|DEVICE_LOST|vkQueueSubmit.*fail|stack overflow|c0000005",
    re.I,
)
COREDUMP_RELEVANT = re.compile(r"wine|proton|steam|pressure-vessel|\.exe|reaper|umu", re.I)


# ---------------------------------------------------------------- helpers
WEBHELPER_RE = re.compile(r"steamwebhelper")


def log_webhelper_crash(line):
    """steamwebhelper-Abstuerze: nur vermerken, kein Diagnose-Paket (wie v1.3)."""
    try:
        WEBHELPER_LOG.parent.mkdir(parents=True, exist_ok=True)
        with WEBHELPER_LOG.open("a") as f:
            f.write(f"{dt.datetime.now():%Y-%m-%d %H:%M:%S} | {line}\n")
    except OSError:
        pass


def wait_for_coredumps():
    """Wartet auf systemd-coredump, damit Coredump-Details vollstaendig sind (wie v1.3)."""
    time.sleep(3)
    waited = 0
    while waited < COREDUMP_WAIT_MAX:
        busy = (subprocess.run(["pgrep", "-x", "systemd-coredump"], capture_output=True).returncode == 0
                or subprocess.run(["pgrep", "-f", "drkonqi-coredump-processor"], capture_output=True).returncode == 0)
        if not busy:
            break
        time.sleep(1)
        waited += 1
def run(cmd, timeout=25):
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout)
        return p.returncode, p.stdout, p.stderr
    except (FileNotFoundError, subprocess.TimeoutExpired) as exc:
        return 127, "", str(exc)


def fmt(t):
    return dt.datetime.fromtimestamp(t).strftime("%Y-%m-%d %H:%M:%S")


def log(msg):
    print(f"[{dt.datetime.now():%H:%M:%S}] {msg}", flush=True)


def line_time(line):
    """Zeitstempel einer 'journalctl -o short-iso' Zeile -> epoch oder None."""
    try:
        return dt.datetime.fromisoformat(line.split(" ", 1)[0]).timestamp()
    except (ValueError, IndexError):
        return None


def cap(text, n=MAX_LOG_LINES):
    lines = text.splitlines()
    if len(lines) > n:
        lines = [f"[... {len(lines) - n} Zeilen gekuerzt ...]"] + lines[-n:]
    return "\n".join(lines) + "\n"


def read_environ(pid):
    try:
        raw = Path(f"/proc/{pid}/environ").read_bytes()
    except OSError:
        return {}
    env = {}
    for item in raw.split(b"\0"):
        if b"=" in item:
            k, v = item.split(b"=", 1)
            env[k.decode(errors="replace")] = v.decode(errors="replace")
    return env


def steam_libraries():
    libs = []
    for root in STEAM_ROOTS:
        if (root / "steamapps").is_dir():
            libs.append(root / "steamapps")
            vdf = root / "steamapps/libraryfolders.vdf"
            try:
                for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(errors="replace")):
                    p = Path(m.group(1)) / "steamapps"
                    if p.is_dir():
                        libs.append(p)
            except OSError:
                pass
            break
    return libs


def game_name(appid):
    for lib in steam_libraries():
        try:
            txt = (lib / f"appmanifest_{appid}.acf").read_text(errors="replace")
            m = re.search(r'"name"\s+"([^"]+)"', txt)
            if m:
                return m.group(1)
        except OSError:
            continue
    return f"app-{appid}"


def safe(name):
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name).strip("_")[:60] or "game"


# ---------------------------------------------------------------- process scan
def scan(detect_umu=True):
    """Liefert ({pid: (kind, appid, args)}, ppid_map, comm_map)."""
    games, ppid, comm = {}, {}, {}
    for entry in os.scandir("/proc"):
        if not entry.name.isdigit():
            continue
        pid = int(entry.name)
        try:
            stat = Path(f"/proc/{pid}/stat").read_text(errors="replace")
            rp = stat.rfind(")")
            comm[pid] = stat[stat.find("(") + 1:rp]
            ppid[pid] = int(stat[rp + 2:].split()[1])
            raw = Path(f"/proc/{pid}/cmdline").read_bytes()
        except (OSError, ValueError, IndexError):
            continue
        args = [a.decode(errors="replace") for a in raw.split(b"\0") if a]
        if not args:
            continue
        if os.path.basename(args[0]) == "reaper" and "SteamLaunch" in args:
            aid = next((a.split("=", 1)[1] for a in args if a.startswith("AppId=")), None)
            if aid:
                games[pid] = ("steam", aid, args)
        elif detect_umu and any(os.path.basename(a) in ("umu-run", "umu_run.py") for a in args[:3]):
            env = read_environ(pid)
            games[pid] = ("umu", env.get("GAMEID", env.get("UMU_ID", "umu-default")), args)
    return games, ppid, comm


def descendants(root, ppid):
    kids, todo = set(), [root]
    children = collections.defaultdict(list)
    for p, pp in ppid.items():
        children[pp].append(p)
    while todo:
        for c in children.get(todo.pop(), []):
            if c not in kids:
                kids.add(c)
                todo.append(c)
    return kids


class Session:
    def __init__(self, pid, kind, appid, args, start=None, name=None):
        self.pid, self.kind, self.appid, self.args = pid, kind, appid, args
        self.start = start or time.time()
        self.end = None
        self.live_pending = None    # Zeitpunkt, ab dem ein Live-Report faellig ist
        self.live_last = 0.0
        self.live_notified = False
        self.name = name or (game_name(appid) if kind == "steam" else f"umu-{appid}")
        env = read_environ(pid)
        self.env = {k: v for k, v in env.items() if k.startswith(
            ("STEAM_COMPAT", "PROTON", "WINE", "DXVK", "VKD3D", "MANGOHUD", "__GL", "__NV", "LD_PRELOAD", "SteamAppId", "GAMEID", "UMU"))}
        self.proton = "STEAM_COMPAT_DATA_PATH" in env or kind == "umu"
        self.kids = []
        self.samples = collections.deque(maxlen=60)


# ---------------------------------------------------------------- collectors
NVSMI_Q = "timestamp,temperature.gpu,power.draw,clocks.gr,clocks.mem,utilization.gpu,memory.used,pstate"


def nvidia_sample():
    if not shutil.which("nvidia-smi"):
        return None
    rc, out, _ = run(["nvidia-smi", f"--query-gpu={NVSMI_Q}", "--format=csv,noheader"], timeout=5)
    return out.strip() if rc == 0 and out.strip() else None


def collect_kernel(since, until):
    rc, out, err = run(["journalctl", "-k", "--since", fmt(since), "--until", fmt(until),
                        "--no-pager", "-o", "short-iso"])
    if rc != 0 or not out.strip():
        # Fallback: dmesg (kann per kernel.dmesg_restrict gesperrt sein)
        rc2, out2, err2 = run(["dmesg", "--time-format", "iso"])
        if rc2 == 0:
            return out2, "dmesg (ungefiltert)"
        return (out or "") + (err or "") + (err2 or ""), "nicht lesbar (Gruppe systemd-journal?)"
    return out, "journalctl -k"


def collect_coredumps(since, until):
    if not shutil.which("coredumpctl"):
        return "", "", []
    args = ["--since", fmt(since), "--until", fmt(until), "--no-pager"]
    rc, lst, _ = run(["coredumpctl", "list", "--no-legend"] + args)
    if rc != 0 or not lst.strip():
        return "", "", []
    _, info, _ = run(["coredumpctl", "info"] + args)
    lines = [l for l in lst.splitlines() if l.strip()]
    return lst, info, lines


def collect_journal(since, until):
    parts = []
    for extra in ([], ["--user"]):
        rc, out, _ = run(["journalctl"] + extra + ["--since", fmt(since), "--until", fmt(until),
                                                    "--no-pager", "-o", "short-iso"], timeout=40)
        if rc == 0 and out.strip():
            parts.append(("### journalctl " + " ".join(extra) + "\n" + out))
    return "\n".join(parts)


def collect_proton(s, outdir):
    """Kopiert Proton-Log und Crashdumps; gibt (Log-Text, Pfade) zurueck."""
    found, text = [], ""
    log_dirs = [Path(s.env.get("PROTON_LOG_DIR", HOME))]
    for d in log_dirs:
        f = d / f"steam-{s.appid}.log"
        try:
            if f.exists() and f.stat().st_mtime >= s.start - 5:
                text = f.read_text(errors="replace")
                (outdir / "proton.log").write_text(cap(text))
                found.append(str(f))
        except OSError:
            pass
    crash = s.env.get("PROTON_CRASH_REPORT_DIR")
    if crash and Path(crash).is_dir():
        dest = outdir / "proton-crash"
        for f in Path(crash).rglob("*"):
            try:
                if f.is_file() and f.stat().st_mtime >= s.start - 5:
                    dest.mkdir(exist_ok=True)
                    shutil.copy2(f, dest / f.name)
                    found.append(str(f))
            except OSError:
                pass
    return text, found


def collect_steam_logs(since):
    out = []
    for root in STEAM_ROOTS:
        d = root / "logs"
        if not d.is_dir():
            continue
        for name in ("console-linux.txt", "compat_log.txt", "steamwebhelper.txt"):
            f = d / name
            try:
                if f.exists() and f.stat().st_mtime >= since - 5:
                    lines = f.read_text(errors="replace").splitlines()[-1500:]
                    out.append(f"### {f}\n" + "\n".join(lines))
            except OSError:
                pass
        break
    return "\n\n".join(out)


def system_info():
    cmds = [["uname", "-a"], ["cat", "/etc/os-release"], ["nvidia-smi"],
            ["vulkaninfo", "--summary"], ["free", "-h"], ["df", "-h", str(HOME)],
            ["systemd-detect-virt"], ["sh", "-c", "echo XDG_SESSION_TYPE=$XDG_SESSION_TYPE"]]
    out = []
    for c in cmds:
        rc, o, e = run(c, timeout=15)
        if rc != 127:
            out.append(f"$ {' '.join(c)}\n{o or e}")
    return "\n".join(out)


# ---------------------------------------------------------------- analyse
def analyse(s, final=True):
    start, end = s.start, s.end or time.time()
    until = end + (GRACE if final else 2)
    dur = int(end - start)
    evidence = []   # (gewicht, text)
    near = end - NEAR_END

    kernel, kernel_src = collect_kernel(start - 2, until)
    xid_lines, kernel_hits = [], []
    for line in kernel.splitlines():
        t = line_time(line)
        if t is not None and not (start - 2 <= t <= until):
            continue
        tag = "nahe am Ende" if (t is not None and t >= near) else "waehrend der Session"
        if WEBHELPER_RE.search(line) and "segfault" in line:
            continue    # steamwebhelper: nur vermerkt, kein Beleg (wie v1.3)
        m = XID_RE.search(line)
        if m:
            code = int(m.group(2))
            xid_lines.append(line)
            evidence.append((3 if tag == "nahe am Ende" else 2,
                             f"NVIDIA Xid {code} ({XID_HINTS.get(code, 'unbekannt')}) - {tag}"))
            continue
        for label, rx in KERNEL_PATTERNS:
            if rx.search(line):
                kernel_hits.append(line)
                evidence.append((3 if tag == "nahe am Ende" else 2, f"Kernel: {label} - {tag}: {line[:160]}"))
                break

    wait_for_coredumps()
    cd_list, cd_info, cd_lines = collect_coredumps(start - 2, until)
    for l in cd_lines:
        if WEBHELPER_RE.search(l):
            log_webhelper_crash("coredump: " + l.strip())
            continue
        rel = bool(COREDUMP_RELEVANT.search(l))
        evidence.append((3 if rel else 1, f"Coredump{'' if rel else ' (evtl. fremder Prozess)'}: {l.strip()[:160]}"))

    if not evidence and not s.samples and dur < 1:
        return None

    # Report-Ordner nur bei Bedarf endgueltig anlegen (siehe unten); zunaechst temporaer sammeln
    stamp = dt.datetime.fromtimestamp(start).strftime("%Y%m%d-%H%M%S")
    outdir = REPORT_DIR / f"{stamp}_{s.appid}_{safe(s.name)}"
    outdir.mkdir(parents=True, exist_ok=True)

    proton_text, proton_files = collect_proton(s, outdir)
    for line in proton_text.splitlines():
        if PROTON_PATTERNS.search(line):
            evidence.append((2, f"Proton-Log: {line.strip()[:160]}"))
            break
    if proton_files and any("crash" in f.lower() or f.endswith((".dmp", ".mdmp")) for f in proton_files[1:]):
        evidence.append((3, "Proton Crash-Report-Dateien vorhanden"))

    score = sum(w for w, _ in evidence)
    strong = any(w >= 3 for w, _ in evidence)
    if strong:
        verdict = "ABSTURZ WAHRSCHEINLICH"
    elif score >= 2:
        verdict = "ABSTURZ MOEGLICH"
    else:
        verdict = "KEINE ABSTURZ-BELEGE"

    if verdict == "KEINE ABSTURZ-BELEGE" and not KEEP_CLEAN:
        shutil.rmtree(outdir, ignore_errors=True)
        # Ein Live-Zwischenbericht derselben Session darf nach Entwarnung nicht bleiben
        (DOWNLOAD_DIR / f"steam-crash-{outdir.name}.zip").unlink(missing_ok=True)
        return verdict, None, evidence

    (outdir / "dmesg.log").write_text(f"# Quelle: {kernel_src}\n" + cap(kernel))
    (outdir / "nvidia-xid.log").write_text("\n".join(xid_lines) + "\n" if xid_lines else "keine Xid-Eintraege\n")
    (outdir / "coredump.txt").write_text(cd_list + "\n" + cd_info if cd_list else "keine Coredumps im Zeitfenster\n")
    journal_text = collect_journal(start - 2, until)
    (outdir / "journal.log").write_text(cap(journal_text))
    (outdir / "steam.log").write_text(cap(collect_steam_logs(start)))
    (outdir / "system-info.txt").write_text(system_info())
    smi_now = run(["nvidia-smi", "-q"], timeout=15)[1] if shutil.which("nvidia-smi") else "nvidia-smi nicht vorhanden\n"
    (outdir / "nvidia-smi.txt").write_text(
        f"# Samples ({NVSMI_Q}), letzte {len(s.samples)}\n" + "\n".join(s.samples) + "\n\n# nvidia-smi -q nach Spielende\n" + smi_now)
    (outdir / "process.txt").write_text(
        f"Name:      {s.name}\nAppID:     {s.appid} ({s.kind})\nPID:       {s.pid}\n"
        f"Proton:    {'ja' if s.proton else 'nein/unbekannt'}\n"
        f"Start:     {fmt(start)}\nEnde:      {fmt(end)}\nDauer:     {dur}s\n"
        f"Kommando:  {' '.join(s.args)}\n\nKindprozesse (zuletzt gesehen):\n"
        + "\n".join(f"  {p} {c}" for p, c in s.kids) + "\n\nRelevante Umgebung:\n"
        + "\n".join(f"  {k}={v}" for k, v in sorted(s.env.items())) + "\n")

    summary = [f"{verdict}: {s.name} (AppID {s.appid})",
               f"Session: {fmt(start)} -> {fmt(end)} ({dur}s), Proton: {'ja' if s.proton else 'nein/unbekannt'}", ""]
    summary += ["Belege:"] + [f"  [{w}] {t}" for w, t in sorted(evidence, key=lambda x: -x[0])] if evidence else ["Keine Belege gefunden."]
    if not proton_text:
        summary += ["", "Hinweis: kein Proton-Log gefunden. Startoption: PROTON_LOG=1 %command% "
                        "(optional PROTON_LOG_DIR=..., PROTON_CRASH_REPORT_DIR=...)."]
    if "Game Recording - game stopped" in journal_text:
        summary += ["", "Hinweis: Steam meldete ein sauberes Spielende ('Game Recording - game stopped')."]
    if not final:
        summary += ["", "Zwischen-Report (Live-Trigger, Spiel lief noch). Wird beim Spielende ersetzt."]
    summary += ["", "Dateien: summary.txt process.txt proton.log proton-crash/ journal.log dmesg.log "
                    "nvidia-xid.log nvidia-smi.txt coredump.txt steam.log system-info.txt"]
    (outdir / "summary.txt").write_text("\n".join(summary) + "\n")

    DOWNLOAD_DIR.mkdir(parents=True, exist_ok=True)
    zbase = DOWNLOAD_DIR / f"steam-crash-{stamp}_{s.appid}_{safe(s.name)}"
    zpath = shutil.make_archive(str(zbase), "zip", root_dir=outdir.parent, base_dir=outdir.name)
    return verdict, Path(zpath), evidence


def kernel_watcher(q, procs):
    """Thread: liest 'journalctl -k -f' und reicht Treffer per Queue an die Hauptschleife."""
    while True:
        try:
            p = subprocess.Popen(["journalctl", "-k", "-f", "-o", "short-iso", "--since", "now", "--no-pager"],
                                 stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, errors="replace")
        except FileNotFoundError:
            log("journalctl nicht gefunden - Live-Kernel-Watcher deaktiviert")
            return
        procs.append(p)
        for line in p.stdout:
            if WEBHELPER_RE.search(line) and "segfault" in line:
                log_webhelper_crash(line.strip())
            elif KERNEL_ALWAYS.search(line):
                q.put(("always", line.strip()))
            elif KERNEL_STEAM_ONLY.search(line):
                q.put(("steam", line.strip()))
        p.wait()
        time.sleep(5)


def run_live(s):
    snap = copy.copy(s)
    snap.end = time.time()
    res = analyse(snap, final=False)
    s.live_last = time.time()
    if res and res[1]:
        verdict, zpath, _ = res
        log(f"LIVE {verdict}: {s.name} -> {zpath}")
        if not s.live_notified:
            s.live_notified = True
            notify(f"{verdict.title()} (live): {s.name}", f"Zwischen-Report: {zpath}")


def notify(title, body):
    if shutil.which("notify-send"):
        run(["notify-send", "-a", "steam-crash-monitor", "-u", "critical", title, body], timeout=5)


# ---------------------------------------------------------------- main loop
KEEP_CLEAN = False


def finish(s):
    s.end = time.time()
    log(f"Ende: {s.name} ({s.appid}) nach {int(s.end - s.start)}s - warte {GRACE}s auf Logs")
    time.sleep(GRACE)
    res = analyse(s)
    if res is None:
        return
    verdict, zpath, evidence = res
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    with (DATA_DIR / "history.log").open("a") as h:
        h.write(f"{fmt(s.start)}\t{s.appid}\t{s.name}\t{int(s.end - s.start)}s\t{verdict}\t{len(evidence)} Belege\n")
    log(f"{verdict}: {s.name}" + (f" -> {zpath}" if zpath else ""))
    if zpath and verdict != "KEINE ABSTURZ-BELEGE":
        notify(f"{verdict.title()}: {s.name}", f"Report: {zpath}")


def main():
    global POLL, GRACE, KEEP_CLEAN, DOWNLOAD_DIR
    ap = argparse.ArgumentParser(description="Steam/Proton Crash Monitor")
    ap.add_argument("--poll", type=float, default=POLL, help="Scan-Intervall in s")
    ap.add_argument("--grace", type=int, default=GRACE, help="Wartezeit nach Spielende in s")
    ap.add_argument("--sample", type=int, default=5, help="nvidia-smi Sample-Intervall in s (0 = aus)")
    ap.add_argument("--keep-clean", action="store_true", help="auch fuer saubere Sessions Reports behalten")
    ap.add_argument("--no-umu", action="store_true", help="umu-run/Faugus-Erkennung abschalten")
    ap.add_argument("--no-live", action="store_true", help="Live-Kernel-Watcher abschalten (nur Auswertung nach Spielende)")
    ap.add_argument("--zip-dir", help="Ausgabeverzeichnis fuer ZIPs (Standard: ~/Downloads)")
    ap.add_argument("--list", action="store_true", help="History anzeigen und beenden")
    a = ap.parse_args()
    if a.list:
        h = DATA_DIR / "history.log"
        print(h.read_text() if h.exists() else "Noch keine History.")
        return
    POLL, GRACE, KEEP_CLEAN = a.poll, a.grace, a.keep_clean
    if a.zip_dir:
        DOWNLOAD_DIR = Path(a.zip_dir).expanduser()
    REPORT_DIR.mkdir(parents=True, exist_ok=True)

    sessions, last_sample, last_kids = {}, 0.0, 0.0
    idle_pending, idle_last = None, 0.0
    q, procs = queue.Queue(), []
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    if not a.no_live:
        threading.Thread(target=kernel_watcher, args=(q, procs), daemon=True).start()
    log(f"Monitor gestartet (Reports: {REPORT_DIR}, ZIPs: {DOWNLOAD_DIR}, live={'aus' if a.no_live else 'an'})")
    try:
        while True:
            games, ppid, comm = scan(detect_umu=not a.no_umu)
            now = time.time()
            for pid, (kind, appid, args) in games.items():
                if pid not in sessions:
                    sessions[pid] = Session(pid, kind, appid, args)
                    s = sessions[pid]
                    log(f"Start: {s.name} (AppID {appid}, {kind}, Proton={'ja' if s.proton else 'nein'})")

            # Kernel-Ereignisse einsammeln
            while True:
                try:
                    kind, line = q.get_nowait()
                except queue.Empty:
                    break
                log(f"Kernel-Ereignis ({kind}): {line[:140]}")
                if sessions:
                    for s in sessions.values():
                        if s.live_pending is None:
                            s.live_pending = now + LIVE_SETTLE
                elif kind == "always" and idle_pending is None and now - idle_last > IDLE_DEBOUNCE:
                    idle_pending = now + LIVE_SETTLE

            for s in sessions.values():
                if s.live_pending and now >= s.live_pending and now - s.live_last >= LIVE_MIN_INTERVAL:
                    s.live_pending = None
                    run_live(s)
            if idle_pending and now >= idle_pending:
                idle_pending, idle_last = None, time.time()
                run_live(Session(0, "none", "none", [], start=time.time() - IDLE_LOOKBACK, name="kein-Spiel-aktiv"))

            for pid in [p for p in sessions if p not in games]:
                finish(sessions.pop(pid))
            if sessions:
                if now - last_kids >= 10:
                    last_kids = now
                    for s in sessions.values():
                        s.kids = [(p, comm.get(p, "?")) for p in sorted(descendants(s.pid, ppid))][:40]
                if a.sample and now - last_sample >= a.sample:
                    last_sample = now
                    smp = nvidia_sample()
                    if smp:
                        for s in sessions.values():
                            s.samples.append(smp)
            time.sleep(POLL)
    finally:
        for p in procs:
            try:
                p.terminate()
            except OSError:
                pass


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
