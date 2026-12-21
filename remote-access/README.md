# Remote Access (Tailscale + Read-Only SMB)

Stream your media library securely to ChannelBox Pis outside your home with **zero router port forwarding** and **no SMB exposure to the public internet**.

- Every ChannelBox Pi (fresh install, updated via **Device → Software update**, or cloned from a golden SD card) comes with Tailscale pre-installed and ready under **Device → Remote access (Tailscale)**.
- Your Linux media server runs one setup script that installs Tailscale and configures a **read-only** Samba share locked to a dedicated no-login user.
- A short Tailscale ACL restricts every tagged ChannelBox Pi (`tag:channelbox`) so it can reach **only TCP port 445** on your media server — nothing else on your network.

---

## 1. Set up your Linux media server

On your Ubuntu, Debian, or Raspberry Pi OS media server, run:

```bash
curl -fsSL https://raw.githubusercontent.com/pluerick/channelbox/main/remote-access/setup-server.sh | bash
```

*(Non-interactive flags are also supported: `--media-dir`, `--share-name`, `--user`, `--password`, `--auth-key`, `--skip-tailscale`.)*

The script will:
1. Install and start Tailscale (`--accept-dns=false`, leaving local DNS untouched).
2. Install Samba if missing and create a locked no-login user (default `channelbox`) with a strong auto-generated password.
3. Back up `/etc/samba/smb.conf` and add a dedicated **read-only** share block (`read only = yes`, `writable = no`, `guest ok = no`).
4. Add `tailscale0` to Samba's `interfaces` list if `bind interfaces only = yes` is active, and open TCP `445` on `tailscale0` if `ufw` is active.
5. Print your **`smb://100.x.y.z/channelbox-media`** address, username, password, and a ready-to-paste Tailscale ACL.

---

## 2. Lock down access with a Tailscale ACL (recommended)

In [Tailscale Admin → Access Controls](https://login.tailscale.com/admin/acls), paste the ACL printed by `setup-server.sh` (replacing `<SERVER_TAILSCALE_IP>` with your server's `100.x.y.z` IP):

```json
{
  "tagOwners": {
    "tag:channelbox": ["autogroup:admin"]
  },
  "acls": [
    {
      "action": "accept",
      "src": ["autogroup:admin"],
      "dst": ["*:*"]
    },
    {
      "action": "accept",
      "src": ["tag:channelbox"],
      "dst": ["<SERVER_TAILSCALE_IP>:445"]
    }
  ]
}
```

Optional for handing out multiple Pis: in **Tailscale Admin → Settings → Keys**, generate a **reusable** auth key tagged `tag:channelbox`. You can paste it directly into any Pi without needing to click a browser approval link for each one.

---

## 3. Connect any ChannelBox Pi

1. Open the Pi's web UI (`http://channelbox-xxxx.local:8778/` or its LAN IP).
2. Go to **Device → Remote access (Tailscale)** and either:
   - Click **Sign in with browser** and approve the printed link, **or**
   - Paste your `tskey-auth-...` key and click **Connect**.
3. Go to **Library**, pick **Network share (SMB)**, and enter the printed address (`smb://100.x.y.z/channelbox-media`), username, and password.
4. Click **Test connection**, check **Approve this whole folder**, and click **Add source**.

> **Note on golden SD card images:** Running `sudo bash /opt/channelbox/pi/prepare-image.sh` automatically logs out and wipes `/var/lib/tailscale/*` while keeping Tailscale installed, so cloned SD cards never share a Tailscale login or IP.

---

## Bandwidth tip

ChannelBox Pis direct-play the raw H.264 file bitrate (typically 3–15 Mbps per 1080p stream) straight from your server. If your home upload bandwidth is limited or relatives want HEVC/4K on an existing smart TV/Roku, see the [Jellyfin Live TV bridge](../jellyfin/README.md) for server-side transcoding instead.
