# Your own relay: calls from any network

On the same Wi-Fi, the phone talks to the computer directly. From anywhere else (mobile data, another Wi-Fi), you
need a route. **Tailscale** is the easiest one (see the main README). The relay is the alternative when you can't
or don't want to run a VPN app on the phone: a tiny program on any server with a public IP, which both the computer
and the phone connect *out* to.

**It can't listen.** The phone and the computer run their own TLS through the relay, and the phone pins the computer's
certificate. So the relay only copies encrypted bytes between two connections it matched by line ID. The computer
proves it owns a line with an HMAC challenge, so the relay secret never crosses the network. Nothing on your computer
or home router is exposed.

- **Cost:** free (Oracle Cloud Always Free), or any small VPS.
- **Data:** about 0.5 MB per minute of call in each direction, plus a tiny keep-alive.
- **Port:** 443 by default, which also gets through strict campus and hotel Wi-Fi.

## Option 1: Oracle Cloud Always Free (about 15 minutes)

1. **Create an account** at [oracle.com/cloud/free](https://www.oracle.com/cloud/free/). It asks for a card to
   verify you, but Always Free resources are never charged. Pick the **home region** nearest you. You can't
   change it later, and Always Free VMs only run in the home region.
   New accounts can take a few minutes to finish provisioning. Until then, the VM form shows no shapes or images.
2. **Create a VM:** *Compute → Instances → Create instance*.
   - Image: **Ubuntu 24.04** (Canonical).
   - Shape: **VM.Standard.E2.1.Micro** (AMD, "Always Free-eligible") or **VM.Standard.A1.Flex** (Ampere) with
     1 OCPU and 6 GB.
   - Networking: keep the default new VCN with a **public subnet**, and *Assign a public IPv4 address*.
   - SSH keys: *Generate a key pair* and download the private key, or paste your own public key
     (`ssh-keygen -t ed25519 -f ~/.ssh/agentline-relay`, then paste `~/.ssh/agentline-relay.pub`).
3. **Open port 443:** on the instance page, open the *subnet → Security Lists → Default Security List →
   Add Ingress Rules*. Set source CIDR `0.0.0.0/0`, IP protocol **TCP**, destination port **443**.
4. **Deploy from your computer**, using the instance's public IP:
   ```sh
   chmod 600 ~/.ssh/agentline-relay          # if you downloaded the key
   agentline relay deploy ubuntu@<public-ip> -i ~/.ssh/agentline-relay
   ```
   This copies `relay.py` to the VM and installs it as a locked-down systemd service. It also opens the port in
   the VM's own firewall (Oracle's Ubuntu images block it by default), generates a secret, and points your computer
   at the relay.
5. **Check it:** `agentline network` should show *Your relay: up*. The phone learns the route the next time it
   connects. To test, turn off Wi-Fi on the phone: the status pill in the app reads "· relay".

## Option 2: any other server

Any Linux machine with a public IP and Python 3 works: Hetzner, DigitalOcean, Lightsail, a home server, or a
Raspberry Pi with a port forwarded on your router. With SSH access, use the same one-liner:

```sh
agentline relay deploy <user>@<host> -i ~/.ssh/<key> [--port 443]
```

Without `deploy` (for example, no sudo over SSH), copy this folder to the server and run it yourself:

```sh
sudo sh install.sh 443                       # prints RELAY_SECRET=...
```

Then point the computer at the server: `agentline relay set <host> <secret> 443`.

Docker or no systemd? Run it in the foreground: `RELAY_SECRET=<long random> python3 relay.py --port 443`.

## Managing it

```sh
agentline network          # all routes and how the phone is connected right now
agentline relay status     # the relay link only
agentline relay off        # stop using it (the server keeps running)
```

On the server: `sudo systemctl status agentline-relay` and `sudo journalctl -u agentline-relay -f`.
The secret is in `/etc/agentline-relay.env`. Delete that file and re-run `install.sh` to rotate it, then run
`agentline relay set` again with the new secret.

## Troubleshooting

| Symptom | Fix |
|---|---|
| `relay=down` / connection timed out | Port 443 isn't open: check the cloud firewall (Oracle security list) *and* the VM firewall (`sudo iptables -L INPUT -n`; `deploy` adds the rule). |
| `relay=down` / auth failed | The secret on the computer doesn't match the server: run `agentline relay set <host> <secret>` with the value from `/etc/agentline-relay.env`. |
| Relay up, but the phone never uses it | The phone learns the route when it connects. Open the app once on Wi-Fi after setting up the relay. |
| Something else already uses 443 on the server | Deploy with `--port 8443` (or any free port) and open that port instead. |
