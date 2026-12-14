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
5. As soon as the Pi connects to your Wi-Fi, HDMI displays both the `.local` address, the direct IP URL, and the 12-character pairing code (press any remote button or wait 35s to dismiss).

## Option B — Cloning a golden SD card image for multiple Pis

Once one Pi (`channelbox` user) is installed and working cleanly:
1. SSH into that Pi and run the golden-image prep script:

```bash
sudo bash /opt/channelbox/pi/prepare-image.sh
sudo poweroff
```

2. Clone the microSD card (for example with Win32DiskImager or Raspberry Pi Imager / `dd`).
3. Put the cloned SD card into a new Pi Zero 2 W and power it on:
   - `channelbox-identity.service` detects the new Pi board serial on first boot, assigns a new unique **`channelbox-<4hex>`** hostname, regenerates a fresh pairing code and secret keys, and wipes any cloned Wi-Fi profile/catalog.
   - `channelbox-wifi-setup.service` starts its **`ChannelBox-<4HEX>`** Wi-Fi Setup Hotspot on HDMI and phone.
