"""Let the phone find this computer on the local network (Bonjour / mDNS service _agentline._tcp).

  macOS    dns-sd (built in)
  Linux    avahi-publish-service (package avahi-utils), else the zeroconf Python package if installed
  Windows  the zeroconf Python package (`agentline install` tries `pip install --user zeroconf`)

Without any of them pairing still works: the app lets you type the address `agentline pair` prints.
"""
import shutil
import socket
import subprocess

from . import system


class _Proc:
    def __init__(self, p, how):
        self.p, self.how = p, how

    def stop(self):
        try:
            self.p.terminate()
        except OSError:
            pass


class _Zeroconf:
    def __init__(self, zc, info):
        self.zc, self.info, self.how = zc, info, "zeroconf"

    def stop(self):
        try:
            self.zc.unregister_service(self.info)
            self.zc.close()
        except Exception:
            pass


def _zeroconf(name, service_type, port, txt):
    from zeroconf import IPVersion, ServiceInfo, Zeroconf        # optional dependency
    ips = system.lan_ips()
    if not ips:
        return None
    full = f"{service_type}.local."
    info = ServiceInfo(full, f"{name}.{full}", port=port, properties=txt,
                       addresses=[socket.inet_aton(ip) for ip in ips],
                       server=f"{socket.gethostname().split('.')[0]}.local.")
    zc = Zeroconf(ip_version=IPVersion.V4Only)
    zc.register_service(info, allow_name_change=True)
    return _Zeroconf(zc, info)


def advertise(name, service_type, port, txt):
    """Start advertising; returns a handle with .stop() and .how, or None if nothing is available."""
    txt_args = [f"{k}={v}" for k, v in txt.items()]
    quiet = dict(stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL)
    if system.IS_MAC and shutil.which("dns-sd"):
        return _Proc(subprocess.Popen(["dns-sd", "-R", name, service_type, "local", str(port), *txt_args], **quiet),
                     "dns-sd")
    if system.IS_LINUX and shutil.which("avahi-publish-service"):
        return _Proc(subprocess.Popen(["avahi-publish-service", name, service_type, str(port), *txt_args], **quiet),
                     "avahi")
    try:
        return _zeroconf(name, service_type, port, txt)
    except ImportError:
        return None
