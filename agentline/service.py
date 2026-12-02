"""Run the daemon in the background, from sign-in, on each operating system.

  macOS    a launchd agent (~/Library/LaunchAgents/io.github.agentline.daemon.plist), restarted if it exits
  Linux    a systemd user service (~/.config/systemd/user/agentline.service), restarted if it exits;
           without systemd, an autostart entry (~/.config/autostart) that runs a small supervisor
  Windows  a "Run" entry for your user (no admin needed) that starts the supervisor with pythonw (no window)

The supervisor (`agentline service-run`) runs the daemon and starts it again if it stops, like launchd and
systemd do. `agentline` restarts the daemon by asking it to exit (API op "shutdown"); whoever supervises it
starts the new code.
"""
import os
import plistlib
import shutil
import subprocess
import sys
import time
from pathlib import Path

from . import config, system

BIN = config.REPO / "bin" / "agentline"
LABEL = "io.github.agentline.daemon"
PLIST = Path.home() / "Library" / "LaunchAgents" / f"{LABEL}.plist"
UNIT = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "systemd" / "user" / "agentline.service"
AUTOSTART = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config")) / "autostart" / "agentline.desktop"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_NAME = "AgentLine"
SUPERVISOR_PID = config.HOME / "service.pid"
STOPPED = config.HOME / "service.stopped"
LOG = config.LOG_DIR / "daemon.log"


def kind():
    """launchd | systemd | windows | autostart"""
    if os.environ.get("AGENTLINE_SERVICE"):                 # tests: force a kind
        return os.environ["AGENTLINE_SERVICE"]
    if system.IS_MAC:
        return "launchd"
    if system.IS_WIN:
        return "windows"
    if shutil.which("systemctl"):
        r = subprocess.run(["systemctl", "--user", "show-environment"], capture_output=True, text=True)
        if r.returncode == 0:
            return "systemd"
    return "autostart"


def path_env(extra_bins):
    """PATH for the daemon: where the agent CLIs, node and the usual tool folders are."""
    dirs = []
    for b in extra_bins:
        if b and Path(b).exists():
            dirs.append(str(Path(b).parent))
            dirs.append(str(Path(os.path.realpath(b)).parent))
    node = shutil.which("node")             # Codex and Gemini CLI are Node programs
    if node:
        dirs.append(str(Path(node).parent))
    dirs += [str(d) for d in system.search_dirs()]
    dirs += os.environ.get("PATH", "").split(os.pathsep)
    seen = []
    for d in dirs:
        if d and d not in seen:
            seen.append(d)
    return os.pathsep.join(seen)


def _launchctl(*args):
    return subprocess.run(["launchctl", *args], capture_output=True, text=True)


def _systemctl(*args):
    return subprocess.run(["systemctl", "--user", *args], capture_output=True, text=True)


def install(extra_bins=()):
    """Start the daemon now and at every sign-in. Returns a description, raises RuntimeError on failure."""
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    STOPPED.unlink(missing_ok=True)
    env_path = path_env(extra_bins)
    k = kind()
    if k == "launchd":
        uid = os.getuid()
        PLIST.parent.mkdir(parents=True, exist_ok=True)
        with open(PLIST, "wb") as f:
            plistlib.dump({
                "Label": LABEL, "ProgramArguments": [sys.executable, str(BIN), "daemon"], "RunAtLoad": True,
                "KeepAlive": True, "EnvironmentVariables": {"PATH": env_path}, "ProcessType": "Interactive",
                "StandardOutPath": str(LOG), "StandardErrorPath": str(LOG),
            }, f)
        _launchctl("bootout", f"gui/{uid}/{LABEL}")
        for _ in range(40):                  # bootout returns before the old daemon is gone; bootstrap would fail (5)
            if _launchctl("print", f"gui/{uid}/{LABEL}").returncode != 0:
                break
            time.sleep(0.25)
        r = None
        for _ in range(5):
            r = _launchctl("bootstrap", f"gui/{uid}", str(PLIST))
            if r.returncode == 0:
                break
            time.sleep(1)
        if r.returncode != 0:
            raise RuntimeError(f"launchctl bootstrap failed: {r.stderr.strip()}")
        return f"starts at login (launchd {LABEL})"
    if k == "systemd":
        UNIT.parent.mkdir(parents=True, exist_ok=True)
        q = lambda s: '"' + str(s).replace("\\", "\\\\").replace('"', '\\"') + '"'
        UNIT.write_text(
            "[Unit]\nDescription=AgentLine: the phone line to your AI agent\n"
            "After=network-online.target\nWants=network-online.target\n\n"
            "[Service]\n"
            f"ExecStart={q(sys.executable)} {q(BIN)} daemon\n"
            f"Environment={q('PATH=' + env_path)}\n"
            f"Environment={q('AGENTLINE_HOME=' + str(config.HOME))}\n"
            "Restart=always\nRestartSec=3\n"
            f"StandardOutput=append:{LOG}\nStandardError=append:{LOG}\n\n"
            "[Install]\nWantedBy=default.target\n")
        _systemctl("daemon-reload")
        r = _systemctl("enable", "agentline.service")
        if r.returncode != 0:
            raise RuntimeError(f"systemctl --user enable failed: {r.stderr.strip()}")
        _systemctl("restart", "agentline.service")
        return "starts at login (systemd user service agentline.service)"
    argv = [system.background_python()] + system.python_argv()[1:] + [str(BIN), "service-run"]
    if k == "windows":
        import winreg
        cmd = " ".join(f'"{a}"' if " " in a or "\\" in a else a for a in argv)
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, RUN_NAME, 0, winreg.REG_SZ, cmd)
        what = "starts when you sign in (Windows Run entry 'AgentLine')"
    else:
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART.write_text("[Desktop Entry]\nType=Application\nName=AgentLine\nNoDisplay=true\n"
                             "Exec=" + " ".join(f'"{a}"' for a in argv) + "\nX-GNOME-Autostart-enabled=true\n")
        what = f"starts when you log in ({AUTOSTART})"
    config.update(service_path=env_path)
    restart()
    return what


def uninstall():
    k = kind()
    if k == "launchd":
        _launchctl("bootout", f"gui/{os.getuid()}/{LABEL}")
        PLIST.unlink(missing_ok=True)
        return
    if k == "systemd":
        _systemctl("disable", "--now", "agentline.service")
        UNIT.unlink(missing_ok=True)
        _systemctl("daemon-reload")
        return
    STOPPED.touch()
    _ask_daemon_to_exit()
    if k == "windows":
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as key:
                winreg.DeleteValue(key, RUN_NAME)
        except OSError:
            pass
    else:
        AUTOSTART.unlink(missing_ok=True)
    pid = _supervisor_pid()
    if pid:
        system.kill_tree(pid)


def _ask_daemon_to_exit():
    from . import proto
    try:
        proto.api("shutdown", timeout=5)
        return True
    except (ConnectionError, OSError, ValueError):
        return False


def restart():
    """Restart the daemon (new settings or new code)."""
    k = kind()
    if k == "launchd":
        _launchctl("kickstart", "-k", f"gui/{os.getuid()}/{LABEL}")
        return
    if k == "systemd":
        _systemctl("restart", "agentline.service")
        return
    STOPPED.unlink(missing_ok=True)
    if _supervisor_pid():
        _ask_daemon_to_exit()             # the supervisor starts it again
        return
    argv = [system.background_python()] + system.python_argv()[1:] + [str(BIN), "service-run"]
    subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     **system.detached())


def _supervisor_pid():
    try:
        pid = int(SUPERVISOR_PID.read_text().strip())
    except (OSError, ValueError):
        return None
    return pid if pid != os.getpid() and system.pid_alive(pid) else None


def run_supervised():
    """`agentline service-run`: keep the daemon running until uninstall says stop."""
    if _supervisor_pid():
        return 0                          # one is already running
    config.HOME.mkdir(parents=True, exist_ok=True)
    SUPERVISOR_PID.write_text(str(os.getpid()))
    config.LOG_DIR.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ)
    saved = config.load().get("service_path")
    if saved:
        env["PATH"] = saved
    fails = 0
    try:
        while not STOPPED.exists():
            started = time.time()
            with open(LOG, "a", encoding="utf-8", errors="replace") as log:
                p = subprocess.Popen(system.python_argv() + [str(BIN), "daemon"], stdin=subprocess.DEVNULL,
                                     stdout=log, stderr=subprocess.STDOUT, env=env, **system.no_window())
                p.wait()
            fails = fails + 1 if time.time() - started < 30 else 0
            time.sleep(min(60, 2 * (1 + fails)))       # crash loop: back off
    finally:
        try:
            if SUPERVISOR_PID.read_text().strip() == str(os.getpid()):
                SUPERVISOR_PID.unlink()
        except OSError:
            pass
    return 0
