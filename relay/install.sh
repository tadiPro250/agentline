#!/bin/sh
# Install the agentline relay as a locked-down systemd service. Run on the VM as root:
#   sudo sh install.sh [port]          (default 443: gets through strict campus / hotel Wi-Fi)
# Prints RELAY_SECRET=... at the end; `agentline relay deploy` reads it for you.
set -e
PORT=${1:-443}
HERE=$(cd "$(dirname "$0")" && pwd)
DIR=/opt/agentline-relay
ENV=/etc/agentline-relay.env

if ! command -v python3 >/dev/null 2>&1; then
  if command -v apt-get >/dev/null 2>&1; then apt-get update -q && apt-get install -yq python3
  elif command -v dnf >/dev/null 2>&1; then dnf install -yq python3
  else echo "install python3 first" >&2; exit 1; fi
fi

mkdir -p "$DIR"
install -m 0644 "$HERE/relay.py" "$DIR/relay.py"

if [ ! -f "$ENV" ]; then
  SECRET=$(python3 -c 'import secrets; print(secrets.token_urlsafe(32))')
  umask 077
  printf 'RELAY_SECRET=%s\nRELAY_PORT=%s\n' "$SECRET" "$PORT" > "$ENV"
fi
sed -i "s/^RELAY_PORT=.*/RELAY_PORT=$PORT/" "$ENV"

cat > /etc/systemd/system/agentline-relay.service <<EOF
[Unit]
Description=agentline relay (blind byte relay between your phone and your Mac)
After=network-online.target
Wants=network-online.target

[Service]
EnvironmentFile=$ENV
ExecStart=$(command -v python3) $DIR/relay.py
DynamicUser=yes
AmbientCapabilities=CAP_NET_BIND_SERVICE
CapabilityBoundingSet=CAP_NET_BIND_SERVICE
NoNewPrivileges=yes
ProtectSystem=strict
ProtectHome=yes
PrivateTmp=yes
PrivateDevices=yes
MemoryMax=128M
Restart=always
RestartSec=2

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable agentline-relay >/dev/null 2>&1
systemctl restart agentline-relay

# Open the port in the VM's own firewall (Oracle Cloud images reject everything but SSH by default).
if command -v firewall-cmd >/dev/null 2>&1 && firewall-cmd --state >/dev/null 2>&1; then
  firewall-cmd -q --permanent --add-port="$PORT/tcp" && firewall-cmd -q --reload
elif command -v iptables >/dev/null 2>&1; then
  iptables -C INPUT -p tcp --dport "$PORT" -j ACCEPT 2>/dev/null || iptables -I INPUT 1 -p tcp --dport "$PORT" -j ACCEPT
  if command -v netfilter-persistent >/dev/null 2>&1; then netfilter-persistent save >/dev/null 2>&1 || true; fi
fi

sleep 1
systemctl is-active --quiet agentline-relay && echo "relay running on port $PORT"
grep '^RELAY_SECRET=' "$ENV"
