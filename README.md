# ChannelBox standalone — 0.5.35

## Hardware and soldering

- [Photo pinout and soldering diagram](docs/wiring.md): the Pi mounted in the
  enclosure, physical pin numbers, separate grounds, and IR receiver legs.
- [Jellyfin Live TV bridge](jellyfin/README.md): run ChannelBox's 200-channel
  dial directly inside an existing Jellyfin server with M3U + XMLTV + Intel
  VAAPI/QSV transcoding (supports HEVC/AV1/4K with no conversion needed).
- [Remote access (Tailscale + read-only SMB)](remote-access/README.md): stream
  your media share securely to ChannelBox Pis anywhere with zero open router
  ports.
- [Model 1 - compact enclosure](hardware/enclosures/model-1-compact/README.md):
  enlarged recessed SD-card opening, 88 x 68 x 38 mm.
- [Model 2 - retro cable box](hardware/enclosures/model-2-cable-box/README.md):
  rectangular keys and removable display blank, 190 x 120 x 42 mm.
- Both models now have **9.16 mm Pi posts**, raised another 3 mm. See the
  [enclosure catalogue and separate downloads](hardware/enclosures/README.md).

## Install on a new Raspberry Pi (one command)

1. Flash **Raspberry Pi OS Lite (64-bit)** with Raspberry Pi Imager. In OS
   customisation set the username `channelbox`, your password, Wi-Fi (optional),
   and enable SSH.
2. Boot the Pi, SSH in, and run:

```bash
curl -fsSL https://raw.githubusercontent.com/pluerick/channelbox/main/install.sh | bash -s -- --reboot
```

That downloads the latest code, installs everything (Node 22, mpv, rclone,
services), and reboots once so the HDMI/IR boot settings apply. Leave off
`-s -- --reboot` to skip the automatic reboot. Run the same command again any
time to update. If no Wi-Fi is configured, the Pi starts a `ChannelBox-XXXX`
setup hotspot (see **NEW-DEVICE.md**).

The Pi Zero 2 W runs its own library, schedules, phone interface, GPIO/IR
controls, and native mpv playback. The gaming PC and Docker container are no
longer part of playback. USB and SD-card libraries work without a network;
SMB libraries need their file server, but no separate ChannelBox server.

Only **H.264 video** enters the library. This checks the probed video codec,
not the filename extension. HEVC/H.265, AV1, MPEG-4, and unknown/unreadable files
are skipped. Unchanged rejected files are cached. A converted file is checked
again when its size or modification time changes. Approvals are retained for
accepted files. ChannelBox never converts, modifies or deletes media files.

Approved videos enter the lineup while scanning continues, so playback does
not wait for every file in a large share to be probed. Recycle-bin and OS
metadata folders are skipped. Folder/file approvals work during a scan, and
individual exclusions are retained across probe failures and retries.

On the Pi, new metadata probes yield to HDMI startup and channel controls.
Cached videos remain available immediately. Player startup reads the running
mpv process's version through IPC; brief local API or player IPC delays keep
the loaded player rather than immediately tearing it down.

The target for the Zero is H.264, 8-bit 4:2:0, up to 1080p30, with supported
audio. H.264 alone does not guarantee every profile or bitrate plays smoothly.
The installer selects the available Pi hardware decoder; Device shows the
reported decoder. Verify playback on the physical Pi after migration.

The dial keeps its 80% TV / 20% movie mix, duplicate prevention, saved clocks,
fast channel controls and three-digit phone/IR tuning. Channel 042 is drawn
directly in mpv using Lua/ASS. It needs no guide-video encoder. Weather/news
are optional; missing online data is shown as `?`.

## Migrate the existing Pi

See **UPGRADE.md** for the exact Windows and PuTTY commands. Migration carries
over the H.264 catalog, approvals, saved SMB credentials, phone pairing,
weather ZIP, IR mappings, and existing physical-button/audio configuration.

The phone address is **http://channelbox-&lt;xxxx&gt;.local:8778/** (or **http://&lt;pi-ip&gt;:8778/**, or `/remote` for the phone-only view). App and display both report **0.5.35**.

New devices automatically receive a unique `channelbox-XXXX` hostname derived from the Pi board serial and start a **`ChannelBox-XXXX`** Wi-Fi Setup Hotspot on HDMI whenever no home Wi-Fi connection is available (see **NEW-DEVICE.md**).

The coordinator listens only on Pi loopback port 8779; its local display worker
serves the phone interface on 8778. Neither process contacts the gaming PC.
Services: `channelbox` and `channelbox-client`. Display configuration:
`/etc/channelbox-client/config.json`. Catalog/credentials: `/var/lib/channelbox`.
Temporary guide files use `/run`, avoiding continual SD-card frame writes.

## Add USB, SD-card, or SMB libraries

Open **Library** on your phone:

1. Choose **USB drive**, **Device / SD card folder**, or **Network share (SMB)**.
2. For a local source, use **Refresh drives**, choose a drive, **Open folders**,
   then **Use this folder**. You can also type an absolute folder path.
3. Approve the folder or choose individual indexed H.264 videos.

The installer creates `~/Media` (for example `/home/channelbox/Media`) as a convenient SD-card media folder.
USB filesystem volumes are discovered and mounted read-only at stable paths
under `/media/channelbox`. FAT, exFAT, NTFS and common Linux filesystems are
supported. Already mounted drives are reused. Encrypted drives must first be
unlocked/mounted by the OS. Existing filesystem permissions still apply.
Unplugging a USB drive retains its catalog. Reconnect it and refresh drives to
restore its mount path. No drive is formatted.

Use the Pi's **USB/OTG data port** with an OTG adapter or hub. The power socket
is not a data port. A powered hub may be needed for a hard disk.

## Windows development

Double-click **ChannelBox.cmd**, or run it in PowerShell. The remote is at
**http://localhost:8780/** and mpv opens video on this PC. The same app, H.264
filter, scheduler, native guide, storage API and web UI run here. No Docker
process is used. Windows drives replace Pi USB/SD paths in this mode.
Development keeps its own catalog and credentials in `dev-data`.

`ChannelBox.cmd -TV` opens the Pi controls. `ChannelBox.cmd -Update` installs the
current bundle on the Pi. `Start-Dev.ps1 -Restart` refreshes only the PC preview.
A fresh PC needs Node 22+, mpv, ffprobe, and rclone for SMB. This working copy
retains the existing Windows mpv/rclone tools in `tools`.

## Retire Docker

After standalone playback is verified, run **Retire-Docker.ps1**. It checks for
the connected standalone Pi, then removes only this ChannelBox project's
containers and their unused image. Other Docker applications are retained.
Catalog backups remain for rollback. Production Docker configuration and
transcoding code are not included in this version.
