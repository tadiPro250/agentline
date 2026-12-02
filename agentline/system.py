"""Everything that differs between macOS, Windows and Linux, in one place.

The rest of AgentLine asks this module for the computer's name, its network addresses, how to start and stop
processes, and how to play a sound. Services (start at login) live in service.py, network discovery in mdns.py,
voices in audio.py.
"""
import ipaddress
import os
import re
import shutil
import signal
import socket
import subprocess
import sys
from pathlib import Path

IS_WIN = os.name == "nt"
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")
NAME = "Windows" if IS_WIN else "macOS" if IS_MAC else "Linux"
EXE = ".exe" if IS_WIN else ""


def python_argv():
    """How to run AgentLine's Python: on Windows always in UTF-8 mode (agents print UTF-8; the console code page
    would mangle it)."""
    return [sys.executable] + (["-X", "utf8"] if IS_WIN else [])


def background_python():
    """The Python to run the daemon with: on Windows pythonw.exe, so no console window opens at sign-in."""
    if IS_WIN:
        w = Path(sys.executable).with_name("pythonw.exe")
        if w.exists():
            return str(w)
    return sys.executable


def computer_name():
    if IS_MAC:
        try:
            n = subprocess.run(["scutil", "--get", "ComputerName"], capture_output=True, text=True,
                               timeout=5).stdout.strip()
            if n:
                return n
        except (OSError, subprocess.SubprocessError):
            pass
    if IS_WIN and os.environ.get("COMPUTERNAME"):
        return os.environ["COMPUTERNAME"].title()
    if IS_LINUX:
        try:
            n = subprocess.run(["hostnamectl", "--pretty"], capture_output=True, text=True, timeout=5).stdout.strip()
            if n:
                return n
        except (OSError, subprocess.SubprocessError):
            pass
    return socket.gethostname().split(".")[0] or "Computer"


# ---------------------------------------------------------------- network addresses
_VIRTUAL = re.compile(r"^(docker|br-|veth|virbr|vmnet|vboxnet|lo|utun|tailscale|zt|wg)", re.I)


def _interfaces():
    """[(interface name or '', IPv4)] for every address the computer has."""
    found = []
    try:
        if IS_WIN:
            out = subprocess.run(["ipconfig"], capture_output=True, text=True, timeout=5).stdout
            iface = ""
            for line in out.splitlines():
                if line and not line.startswith(" "):
                    iface = line.strip().rstrip(":")
                m = re.search(r"IPv4[^:]*:\s*(\d+\.\d+\.\d+\.\d+)", line)
                if m:
                    found.append((iface, m.group(1)))
        elif shutil.which("ip"):
            out = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=5).stdout
            for m in re.finditer(r"^\d+:\s+(\S+)\s+inet\s+(\d+\.\d+\.\d+\.\d+)", out, re.M):
                found.append((m.group(1), m.group(2)))
        else:
            out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=5).stdout
            iface = ""
            for line in out.splitlines():
                if line and not line[0].isspace():
                    iface = line.split(":")[0]
                m = re.search(r"\binet (?:addr:)?(\d+\.\d+\.\d+\.\d+)", line)
                if m:
                    found.append((iface, m.group(1)))
    except (OSError, subprocess.SubprocessError):
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            found.append(("", info[4][0]))
    except OSError:
        pass
    return found


def all_ipv4():
    seen = []
    for _, ip in _interfaces():
        if ip not in seen:
            seen.append(ip)
    return seen


def _primary_ip():
    """The address the computer would use to reach the internet (no packet is sent)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))
        return s.getsockname()[0]
    except OSError:
        return None
    finally:
        s.close()


def lan_ips():
    """Private (home/office network) IPv4 addresses, the one used for the internet first."""
    tailnet = ipaddress.ip_network("100.64.0.0/10")
    out = []
    for iface, ip in [("", _primary_ip() or "")] + _interfaces():
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if not a.is_private or a.is_loopback or a.is_link_local or a in tailnet or ip in out:
            continue
        if iface and _VIRTUAL.match(iface):
            continue
        out.append(ip)
    return out


# ---------------------------------------------------------------- processes
def detached():
    """Popen keyword arguments for a process that outlives us and has no console window."""
    if IS_WIN:
        flags = subprocess.CREATE_NEW_PROCESS_GROUP | 0x08000000      # CREATE_NO_WINDOW
        return {"creationflags": flags}
    return {"start_new_session": True}


def no_window():
    """Popen keyword arguments so a helper doesn't flash a console window on Windows."""
    return {"creationflags": 0x08000000} if IS_WIN else {}


def pid_alive(pid):
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if IS_WIN:
        import ctypes
        k32 = ctypes.windll.kernel32
        h = k32.OpenProcess(0x1000, False, pid)              # PROCESS_QUERY_LIMITED_INFORMATION
        if not h:
            return False
        code = ctypes.c_ulong()
        ok = k32.GetExitCodeProcess(h, ctypes.byref(code))
        k32.CloseHandle(h)
        return bool(ok) and code.value == 259                # STILL_ACTIVE
    try:
        os.kill(pid, 0)
        return True
    except PermissionError:
        return True
    except OSError:
        return False


def kill_tree(pid):
    """Stop a process and everything it started. True if it was running."""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if IS_WIN:
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, **no_window())
        return r.returncode == 0
    try:
        os.killpg(pid, signal.SIGTERM)
        return True
    except OSError:
        try:
            os.kill(pid, signal.SIGTERM)
            return True
        except OSError:
            return False


# ---------------------------------------------------------------- sound
def play_wav(path):
    """Play a WAV file on the computer's speakers (used by `agentline voice try`)."""
    path = str(path)
    if IS_WIN:
        import winsound
        winsound.PlaySound(path, winsound.SND_FILENAME)
        return True
    for player in (["afplay"], ["paplay"], ["pw-play"], ["aplay", "-q"], ["ffplay", "-nodisp", "-autoexit", "-loglevel", "quiet"]):
        if shutil.which(player[0]):
            subprocess.run(player + [path])
            return True
    return False


# ---------------------------------------------------------------- paths
def is_path(name):
    """True if `name` is a path (not a bare command name)."""
    return os.sep in name or (os.altsep or "/") in name


def search_dirs():
    """Extra folders where command-line tools hide when PATH doesn't list them (e.g. under launchd or systemd)."""
    h = Path.home()
    dirs = [h / ".local" / "bin", h / ".npm-global" / "bin", h / ".bun" / "bin", h / ".cargo" / "bin"]
    if IS_WIN:
        appdata = Path(os.environ.get("APPDATA", h / "AppData" / "Roaming"))
        local = Path(os.environ.get("LOCALAPPDATA", h / "AppData" / "Local"))
        dirs += [appdata / "npm", local / "Programs" / "claude", h / ".claude" / "local",
                 local / "Microsoft" / "WindowsApps"]
    else:
        dirs += [Path("/opt/homebrew/bin"), Path("/usr/local/bin"), Path("/usr/bin"), Path("/snap/bin"),
                 h / ".claude" / "local"]
    return dirs


def which(name):
    """Like shutil.which, but also looks in search_dirs(); on Windows also finds .cmd/.exe shims."""
    found = shutil.which(name)
    if found:
        return found
    exts = ["", ".exe", ".cmd", ".bat"] if IS_WIN else [""]
    for d in search_dirs():
        for ext in exts:
            p = d / (name + ext)
            if p.is_file():
                return str(p)
    return None
