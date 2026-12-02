"""Calls from any network without a server: if Tailscale runs on the Mac and the phone, the phone reaches the
Mac's tailnet address directly (WireGuard, peer to peer, or via Tailscale's own relays when NAT blocks that).

The line still runs our own TLS with the pinned certificate on top, so Tailscale only carries encrypted bytes.
Nothing listens on the internet: only devices signed in to your tailnet can even open the connection.
"""
import ipaddress
import re
import shutil
import subprocess
import time

from . import config

CGNAT = ipaddress.ip_network("100.64.0.0/10")
_CANDIDATES = ("tailscale", "/usr/local/bin/tailscale", "/opt/homebrew/bin/tailscale",
               "/Applications/Tailscale.app/Contents/MacOS/Tailscale")
_cache = {"at": 0.0, "ip": None}


def _from_cli():
    for exe in _CANDIDATES:
        path = shutil.which(exe) if "/" not in exe else exe
        if not path:
            continue
        try:
            out = subprocess.run([path, "ip", "-4"], capture_output=True, text=True, timeout=3).stdout
        except (OSError, subprocess.SubprocessError):
            continue
        for line in out.split():
            if _is_tailnet(line):
                return line
    return None


def _from_interfaces():
    """Tailscale's macOS app may not have a CLI on PATH: its utun interface still carries a 100.64/10 address."""
    try:
        out = subprocess.run(["ifconfig"], capture_output=True, text=True, timeout=3).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    for ip in re.findall(r"\binet (\d+\.\d+\.\d+\.\d+)", out):
        if _is_tailnet(ip):
            return ip
    return None


def _is_tailnet(ip):
    try:
        return ipaddress.ip_address(ip) in CGNAT
    except ValueError:
        return False


def address(max_age=60):
    """The Mac's Tailscale IPv4 address, or None when Tailscale is off, missing or disabled in config."""
    cfg = config.load()
    if not cfg.get("tailnet", True):
        return None
    if time.time() - _cache["at"] > max_age:
        _cache["ip"] = _from_cli() or _from_interfaces()
        _cache["at"] = time.time()
    return _cache["ip"]


def public_info(cfg):
    """What the phone needs to reach us over Tailscale (sent inside the TLS line only)."""
    ip = address()
    return {"host": ip, "port": int(cfg["port"])} if ip else None


def is_tailnet_peer(peer):
    return _is_tailnet(peer)
