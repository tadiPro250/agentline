# Your relay: calls from any network

At home or on campus Wi-Fi the phone talks to the Mac directly. Anywhere else (another Wi-Fi, mobile data)
both connect *out* to a small relay you run on any machine with a public IP. A free cloud VM is plenty.

**It can't listen.** The phone and the Mac run TLS through the relay, and the phone pins the Mac's
certificate, so the relay only copies encrypted bytes between connections it matched by line ID. The Mac
proves it owns the line with an HMAC challenge, so the relay secret never crosses the network.

## Set up (about 10 minutes, free)

1. Create a VM. **Oracle Cloud Always Free** works well: Ubuntu, the free "Ampere" or "AMD micro" shape,
   in the region nearest you (Mumbai or Hyderabad from India). Add your SSH key when creating it.
2. In the VM's network settings (Oracle: *Virtual Cloud Network → Security List → Add Ingress Rule*) allow
   **TCP 443** from `0.0.0.0/0`.
3. On your Mac:
   ```sh
   agentline relay deploy ubuntu@<vm-public-ip> -i ~/.ssh/<your-key>
   ```
   This copies `relay.py`, installs a locked-down systemd service, opens the VM firewall port, and points
   your Mac at it. Your phone learns the route the next time it connects.

Check it with `agentline relay status`. Turn it off with `agentline relay off`.

Manual install on any Linux box: copy this folder, run `sudo sh install.sh [port]`, then on the Mac
`agentline relay set <host> <secret> [port]`.

Data use on mobile: about 0.5 MB per minute of call each way (uncompressed 16 kHz speech), plus a tiny
keep-alive.
