# Setting up a new ChannelBox device (2nd Pi / new SD card)

## Option A — Fresh Raspberry Pi OS Lite 64-bit SD card

1. Open **Raspberry Pi Imager** and pick:
   - **Device**: Raspberry Pi Zero 2 W
   - **OS**: Raspberry Pi OS Lite (64-bit, Bookworm or Trixie)
   - **Storage**: your microSD card
2. Click **Edit Settings** (OS Customisation):
   - **Username**: `channelbox`
   - **Password**: choose your device password
   - **Wi-Fi** *(optional for first deploy — or leave blank and configure via the ChannelBox Setup Hotspot later)*
   - **Services**: Enable SSH (Use password authentication)
   - *(Hostname can stay `raspberrypi` or `channelbox` — the installer automatically assigns a unique `channelbox-XXXX` hostname derived from the Pi's board serial.)*
3. Boot the Pi and note its IP address (from your router or nmap/ping), then deploy directly from PowerShell on your PC:

```powershell
Set-Location 'C:\Users\pluer\Documents\ChatGPT\roland\channelbox-thinclient'
powershell -NoProfile -ExecutionPolicy Bypass -File .\Pi-Loop.ps1 -Pi <NEW-PI-IP> -User channelbox -AcceptHostKey -Action deploy
```

4. Reboot once after first install so HDMI/IR overlays (`gpio-ir`, `vc4-kms-v3d`, `video=HDMI-A-1:1920x1080@60D`) take effect:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\Pi-Loop.ps1 -Pi <NEW-PI-IP> -User channelbox -Action run -Command 'cb_sudo reboot'
```

Wait ~30 seconds, then open the unique phone URL shown on the TV (or `http://channelbox-<xxxx>.local:8778/` / `http://<NEW-PI-IP>:8778/`).

## Wi-Fi Setup Mode (Hotspot Captive Portal)

Whenever a ChannelBox Pi boots without a working Wi-Fi connection (or loses Wi-Fi for more than 45 seconds):
1. It creates a Wi-Fi hotspot named **`ChannelBox-XXXX`** (matching the last 4 characters of its unique `channelbox-xxxx` hostname) and displays step-by-step instructions on HDMI.
2. Connect your phone to `ChannelBox-XXXX`. A Wi-Fi setup page pops up automatically (or open **`http://10.42.0.1`** in your phone browser).
3. Select your home Wi-Fi network, enter its password, and tap **Connect to Wi-Fi**.
4. The setup page gives you the exact **`http://channelbox-xxxx.local:8778`** address to open once you switch your phone back to your home Wi-Fi.
5. As soon as the Pi connects to your Wi-Fi, HDMI displays both the `.local` address and the direct IP URL (press any remote button or wait 60s to dismiss).

## Option B — Cloning a golden SD card image for multiple Pis

Once one Pi (`channelbox` user) is installed and working cleanly:
1. SSH into that Pi and run the golden-image prep script:

```bash
sudo bash /opt/channelbox/pi/prepare-image.sh
sudo poweroff
```

2. Clone the microSD card to a `.img` file (for example with **Win32DiskImager** Read).
3. **Shrink the `.img` once** so it fits on *any* 8 GB / 16 GB / 32 GB+ microSD card (different 16 GB cards vary slightly in exact sector count, so raw unshrunk reads often fail to fit):
   - Copy the `.img` to an Ubuntu machine (or open **WSL** on Windows) and run:

```bash
sudo bash pi/shrink-image.sh channelbox.img channelbox-golden.img
```

   - This shrinks the image from ~15 GB down to **~3.6 GB**, preserves the `PARTUUID`, and flashes 4× faster in Win32DiskImager or Raspberry Pi Imager.
4. Put the cloned SD card into a new Pi Zero 2 W and power it on:
   - `channelbox-identity.service` **automatically expands** the root partition and ext4 filesystem online to fill the entire target SD card on first boot (`growpart` + `resize2fs`).
   - It detects the new Pi board serial, assigns a new unique **`channelbox-<4hex>`** hostname, regenerates fresh internal device keys, and enables IR with the 13 standard Insignia/Roku (`0x8605`) defaults.
   - Tailscale stays pre-installed with no saved login (`prepare-image.sh` clears `/var/lib/tailscale/*`), ready to sign in under **Device → Remote access (Tailscale)** (see [remote-access/README.md](remote-access/README.md)).
   - `channelbox-wifi-setup.service` starts its **`ChannelBox-<4HEX>`** Wi-Fi Setup Hotspot on HDMI and phone (or plays right away if a USB media drive is plugged in).
