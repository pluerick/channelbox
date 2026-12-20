# Migrate to standalone ChannelBox 0.5.31

0.5.31 adds automatic first-boot root partition & ext4 expansion (`growpart` + `resize2fs`) in `pi/ensure-identity.sh`, apt/journal cleanup in `pi/prepare-image.sh`, and a new `pi/shrink-image.sh` helper so golden `.img` files shrink down to ~3.6 GB and flash onto any 8 GB / 16 GB / 32 GB+ microSD card regardless of sector count variance.

0.5.30 enables IR by default with the 13 standard Insignia/Roku TV (`0x8605`) codes preloaded on fresh/imaged devices (while preserving existing saved IR settings on upgrades), replaces the TV Guide (`042`) news & weather panels with an offline setup notice when playing from USB without Wi-Fi, and fixes hot-unplugging/swapping USB drives so auto-added libraries are cleaned up immediately, offline USB items leave the playable pool, and stale `/media/channelbox/*` mounts are unmounted automatically (`pi/media-helper.py`).

0.5.29 moves the official physical Power button wiring to **GPIO 3 (physical pin 5)** for wake-from-halt + 4-second hold safe OS shutdown (`pi/power-helper.py`, while keeping legacy GPIO 17 / pin 11 compatible in software), adds **Reboot Pi** / **Shut down Pi** buttons + CPU temperature & Wi-Fi signal diagnostics in **Device** settings, adds **Last** (`LAST`) & **Guide** (`042`) controls and live **Closed Captions (`CC`)** subtitle toggling across the web remote, keyboard (`L`/`G`/`C`), and IR handset, and updates all wiring diagrams ([docs/wiring.md](docs/wiring.md)).

0.5.28 adds a **Hold music volume** slider (0–100%) in the **TV Guide music** settings card (applied live on channel 042 without restarting playback, persisted across reboots, and automatically reset to 100% when switching back to TV channels), and adds default IR remote assignments (standard Insignia/Roku TV NECX `0x8605` codes for Power, CH+/CH-, and 0–9) when enabling IR on an unprogrammed unit alongside a **Restore standard TV defaults** button (preserving any existing custom IR mappings on upgrade).

0.5.27 fixes two standalone usability bugs: turning power off with a USB drive attached now stays in standby instead of auto-restarting 5 seconds later (`app/src/server.mjs`), and small libraries (fewer than 199 videos) now evenly populate all 199 content channels across the dial instead of leaving dead channels (`app/src/scheduler.mjs`).

0.5.26 removes remote pairing code authentication completely so anyone on the home Wi-Fi can open the remote/library page directly without entering a pairing code, and removes pairing codes from all HDMI screens, installer output, and Device settings.

0.5.25 fixes the playback backdrop overlay sticking over active video (`pi/agent.py`, `pi/channelbox-overlay.lua`): prevents Wi-Fi status refreshes from aborting an in-flight `loadfile`, suppresses setup/timeout Wi-Fi backdrops during active video playback, waits for `vo-configured` before clearing the loading overlay (restarting audio-only loads after 12s), and flushes the DRM overlay plane when clearing backdrops.

0.5.24 fixes `pi/media-helper.py` `lsblk` JSON discovery (`NAME,PKNAME`) so USB drive partitions mount reliably on Raspberry Pi OS Trixie, and quotes `NODE_OPTIONS` in `channelbox.service` so DNS/family flags are passed to Node.

0.5.23 fixes Node.js 22 Happy Eyeballs (`autoSelectFamily`) and IPv6 ULA `fetch failed` timeouts on **Software update** checks and online weather/headlines by enforcing IPv4-first resolution and disabling Node's `250ms` address-family race in `app/src/server.mjs`, `pi/install-standalone.sh`, `pi/agent.py`, and `pi/update-helper.py`.

0.5.22 ships Raspberry Pi OS Trixie golden-image fixes, plug-and-play USB autoplay, 5-minute hotspot timeout protection, the empty-media HDMI pairing screen, and an in-app **Software update** installer:
- Restores non-root ownership on `/var/lib/channelbox/state.json` and `/etc/channelbox-client/config.json` after `.firstboot` initialization in `pi/ensure-identity.sh` and `pi/install-standalone.sh`.
- Clears Trixie Netplan/cloud-init Wi-Fi configs (`/etc/netplan/*.yaml`, `/boot/firmware/network-config`, `99-channelbox-no-network.cfg`) in `pi/prepare-image.sh` so cloned/prepared SD cards truly boot into Wi-Fi Setup Mode.
- Hardens Pi Zero 2 W AP activation (`rfkill unblock wifi`, explicit channel `6`, `ipv6.method disabled`, `TimeoutExpired`-safe `nmcli` calls, offline `channelbox.service` start without waiting on `network-online.target`).
- Automatically detects and plays H.264 media from plugged-in USB drives (with `/sys/block` zero-overhead idle polling, skipping or cancelling the Wi-Fi Setup Hotspot when offline USB media is attached, and booting back to Setup Hotspot when rebooted without USB media), and pauses the Setup Hotspot after 5 minutes to prevent overheating.
- Adds a **Software update** check & one-click installer in the **Device** settings tab (`POST /api/update/check`, `POST /api/update/install`, detached `pi/update-helper.py`).
- Displays a dedicated **READY TO PAIR · ADD MEDIA** HDMI screen (with `.local` URL, direct IP, and grouped 12-character pairing code) automatically whenever a Pi has `0` approved playable videos, and accepts spaces/hyphens when typing the pairing code.

0.5.20 simplifies the TV Guide (`042`) **WORLD NEWS** panel to a clean, full-height rotating-headline card without the bottom scrolling ticker or `"BBC HEADLINES"` subtitle.

0.5.19 tracks TV Guide MP3 playback continuously on a live virtual clock, adds live current temperature to the forecast strip, and expands BBC World News into a full-size framed news panel:
- Stores the uploaded MP3 duration & live-clock origin so returning to Channel `042` resumes cleanly at the current track offset (via frame-accurate MP3 byte seeking in `pi/guide_stream.py` and one-shot `livePosition` seek in Windows dev).
- Fetches Open-Meteo `current` temperature & weather code and displays `NOW <temp>°F · <condition>` alongside city/ZIP in the weather strip.
- Replaces the small top-row news strip with a full-size `415×160` framed **WORLD NEWS** panel featuring a 3-line rotating headline and a wider scrolling ticker bar below.

0.5.18 adds looping TV Guide (`042`) background MP3 music upload and crisp vector weather icons across both Raspberry Pi and Windows dev:
- Upload or remove an MP3 track from the **Device** tab (`POST /api/guide-music` / `POST /api/guide-music/remove`); it loops seamlessly whenever Channel `042` (TV Guide) is active.
- Renders multi-color broadcast vector weather icons (Cairo on Pi, ASS vectors on Windows dev) inside the 3-day TV Guide weather cards.

0.5.17 adds zero-config Wi-Fi Setup Mode, unique multi-device hostnames (`channelbox-XXXX`), streamlined `channelbox` user installation, and cloneable SD image preparation while preserving all `0.5.11`–`0.5.16` performance and UI features:
- Automatically launches a **`ChannelBox-XXXX`** Wi-Fi Setup Hotspot + captive portal (`http://10.42.0.1`) with live HDMI setup/connected screens whenever no Wi-Fi connection is available.
- Assigns a unique `channelbox-<4hex>` hostname per Pi board serial (preserving existing configured devices) and adds `sudo bash /opt/channelbox/pi/prepare-image.sh` for creating cloneable golden SD cards.
- Integrates `gpio-ir`, `vc4-kms-v3d` `176 MiB` CMA, `gpu_mem=64`, `video=HDMI-A-1:1920x1080@60D`, `zram` swap sizing, persistent journal, hardware watchdog, and `dnsmasq-base` directly into `pi/install-standalone.sh`.

0.5.16 adds six quality-of-life upgrades while keeping all `0.5.11`–`0.5.15` zero-copy playback, 20 FPS TV Guide (`042`), overlay persistence, and `iMon`-free IR immunity intact:
- Extends digit entry timeout from 3s to 7s and auto-tunes 2-digit channels starting with `3`–`9` (such as `42` for TV Guide) immediately without waiting for a third digit.
- Preserves your saved channel and schedule across standby/power-on and Pi reboots; wipes to a fresh lineup via the web UI button or by holding the physical GPIO/IR Power button down for 10 seconds.
- Adds a dedicated phone-fit remote-only view at `/remote` (plus one-tap header toggle), and hides IR programming controls unless **Enable IR** is checked.
- Displays an instant animated retro CRT power-on loading screen from the moment Power is pressed until playback begins.

0.5.15 eliminates phantom ambient-light IR triggers (`iMon` / Protocol 23) across kernel, Pi worker, and Node server layers while keeping all `0.5.11`–`0.5.14` video, overlay, and TV Guide performance improvements intact:
- Restricts `pi/prepare-ir.sh` (`ir-keytable`) to structured remote decoders (`lirc`, `nec`, `rc-5`, `rc-6`, `jvc`, `sony`), disabling checksum-less `imon` noise decoding.
- Explicitly drops Protocol 23 (`iMon`) frames in `pi/infrared.py` (`IrWorker`) and `app/src/infrared.mjs` (`Infrared.receive()`) before learning or action dispatch.

0.5.14 upgrades TV Guide (`042`) on the Pi to a smooth **20 FPS** (exact 60 Hz ÷ 3 cadence, 0 dropped frames) cached-row `1280x720 yuv420p` rawvideo stream (`pi/guide_stream.py`) while keeping `0.5.11` zero-copy `1080p60` playback and `0.5.13` overlay stability completely intact:
- Pre-renders TV Guide header, horizontal news ticker strip, and alternating channel rows once via Cairo/Pango/Swscale (`pi/guide_stream.py`) and assembles each frame via fast YUV420P memory copies (`~5.3 ms/frame`) instead of re-shaping `libass` text every frame (~8–9 FPS).
- Streams `1280x720 yuv420p @ 20 FPS` (`cache=yes,cache-secs=0.3`) over an authenticated loopback-only URL (`127.0.0.1`) when tuned to `042`, immediately tearing down and restoring zero-copy `v4l2m2m` playback when leaving `042`.

0.5.13 fixes the TV Guide (`042`) blank screen and post-guide / loading OSD overlay disappearance while preserving `0.5.11` zero-copy 1080p60 playback:
- Enables `--force-rgba-osd-rendering=yes` so `mpv` composites active `libass` OSD layers (TV Guide `042` and the `blackout` + tuning overlay) within VideoCore IV's `2048x2048` `GL_MAX_TEXTURE_SIZE` limit instead of spilling to `4096x2048`.
- Removes the redundant covered `1280x720` background rectangle in `app/device/channelbox-guide.lua`, captures combined `mpv` `stdout`/`stderr` warning logs in `pi/agent.py`, unpauses `mpv` on `guide` entry, and tears down `channelbox-guide` cleanly on `empty`/`loading` exits.

0.5.12 fixes rapid channel-flip overlay dropouts/delays while preserving `0.5.11` zero-copy 1080p60 playback:
- Removes the 1-second `file_info` `mtime` skip in `pi/channelbox-overlay.lua`, enforces a full 5-second persistent window after the last channel move, and refreshes active overlays at `0.5s` intervals.
- Cancels stale in-flight `loadfile` opens immediately on rapid flips, fixes the `playback_worker` wakeup race, pushes `channelbox-overlay-refresh` when `loading` clears, and enables `mpv`/Lua stderr warning logging.

0.5.11 enables true zero-copy `v4l2m2m` hardware H.264 decode via `drmprime-overlay` on Pi Zero 2 W (`0` dropped frames and ~24–26% CPU even on `10–31 Mbps` 1080p remuxes):
- Maps video to `--drm-drmprime-video-plane=primary` and the OSD/Guide layer to `--drm-draw-plane=overlay` at `--drm-mode=1920x1080@60`, restoring `v4l2m2m,v4l2m2m-copy` so VideoCore IV HVS scans `YU12` frames directly without `EINVAL` downscale failures or CPU frame copying.
- Adds `v3d_freq=450` and `h264_freq=400` in `/boot/firmware/config.txt` and `video=HDMI-A-1:1920x1080@60D` in `/boot/firmware/cmdline.txt`.

0.5.10 fixes rapid channel-flip freezes and navigation overlay lag on Pi Zero 2 W:
- Caps glibc malloc arenas (`MALLOC_ARENA_MAX=2`, `MALLOC_TRIM_THRESHOLD_=131072`) for `mpv`, `channelbox`, and `channelbox-client` to eliminate `mpv` arena/swap bloat (~100 MB anon / 117 MB swap) and Node stall spikes.
- Refreshes `channelbox-overlay.lua` and pauses active playback immediately on dial generation changes (waking `playback_worker` immediately and fixing `mtime` 1-second granularity skips) while coalescing rapid flips with an adaptive settle debounce (`0.40s` rapid / `0.15s` normal).
- Adds `Library.findById()` and a `WeakMap` display-title cache in Node to avoid linear 2,700-item scans and repeated title parsing on every channel press.

0.5.9 implements faster channel switching, 1080p framerate improvements, and Pi OS/guide/UI optimizations:
- Adds `--hr-seek=no`, `--sid=no`, tighter probe (`500 ms` / `512 KB`), `0.35s` initial cache wait, faster dial polling/debounce, skipping redundant `channelbox-guide ''` IPC calls, and keyframe-first catch-up tolerance (`>8s`).
- Splits static media index into `catalog.json` so `state.json` shrinks ~100×, and skips `.bak`/`fsync` on tmpfs `guide.json`.
- Increases SMB CIFS `rsize=524288`, configures `zram0` with `lz4`, disables unused Bluetooth/camera ISP, tunes Pi clocks (`1200/500/400`), shortens tune banner to 3s, optimizes TV Guide Lua rendering (`12 Hz` + cell/header caching), and reduces phone UI background polling.

0.5.8 fixes the 0.5.7 black-screen regression on VideoCore IV by restoring `v4l2m2m-copy` hardware decode (zero-copy `v4l2m2m` via `drmprime-overlay` fails VC4 atomic plane commits with `EINVAL` or leaves the primary video plane unbound) while retaining Tier 1 kernel CIFS SMB mounting, `--opengl-pbo=yes`, and fast channel-start cache/demuxer tuning.

0.5.7 implements Tier 1 playback and SMB performance upgrades:
- Mounts Pi SMB shares read-only via kernel CIFS (`pi/smb-helper.py`) with automatic `rclone` fallback, removing HTTP loopback overhead and `rclone` session drops during playback.
- Adds fast channel-start `mpv` cache/demuxer flags (`--cache-pause-initial=yes --cache-pause-wait=0.5 --demuxer-lavf-o=analyzeduration=1000000,probesize=1000000`) and `--opengl-pbo=yes`.
- Prefers zero-copy `v4l2m2m` hardware decode with `v4l2m2m-copy` fallback on top of the restored 256 MiB CMA pool.

0.5.6 fixes TV Guide (`042`) alternating row colors swapping every row step as the guide scrolls by keying stripe parity on the channel row index instead of the viewport slot index.

0.5.5 fixes Pi channel-switch stalls, framerate, and frozen frames:
- Forces `mpv` DRM output to `1280x720@60` with `--gpu-dumb-mode=yes --sws-fast=yes --framedrop=vo` so VideoCore IV renders directly at 720p60 without 1080p FBO upscaling overhead.
- Clears the previous frame immediately (`stop` + `channelbox-overlay-refresh`) on channel switches and keeps the blackout/mute active until `seeking` and `core-idle` are both false.
- Fixes `NetworkShares.healthy()` to reject HTTP `500` responses, adds `RCLONE_CONFIG_CHANNELBOX_IDLE_TIMEOUT=30s` and SMB retries, logs redacted `rclone` errors, and stops paused scans from blocking `rclone` recovery.
- Fixes `agent.py` decoder cache so `v4l2m2m-copy` isn't masked by `?` on slow stream starts.

0.5.4 eliminates Pi background thrashing and improves observability:
- Long-polls `/api/device/state` with HTTP keep-alive and reuses a persistent `mpv.sock` connection, removing 10 Hz socket/JSON churn.
- Trims `/api/device/dial` to lightweight schedule/title lookups, caches tool paths, compacts `state.json` (omitting redundant `schedule.pool` on disk), and reduces scan write frequency.
- Pauses automatic background `ffprobe` scans during active playback (resuming in standby or on manual scan), backs off failing probes, and avoids killing a healthy shared `rclone` server during scans.
- Limits `rclone` memory (`GOMEMLIMIT=24MiB`, `GOGC=50`) and Node heap (`96 MiB`), uses `v4l2m2m-copy` hardware decode, keyframe catch-up seeks, and `6 MiB` demuxer cache, reduces Lua overlay `display.json` reads via file-info checks, disables Wi-Fi power saving, and sends `channelbox-client` logs to `journalctl`.

0.5.3 removes the separate mpv version subprocess from HDMI startup. The actual
player gets up to 20 seconds to answer IPC during startup, and a brief IPC or
local API delay keeps the existing player instead of immediately restarting it.
Pi metadata probes wait 15 seconds at startup, yield between new files, and
pause briefly during channel controls. Unchanged cached files bypass this wait.
Linux metadata probes run at lower CPU priority. The PC dev scanner is unchanged.

0.5.2 fixes empty channels during an unfinished scan. Validated, approved
H.264 files now enter the schedule immediately, with subsequent updates
batched about every two seconds. Existing programs and the selected channel
keep their clocks. Startup also uses already cached videos immediately.
Folder and individual approvals can be changed during scanning; rejected
updates are refreshed in the interface, and explicit exclusions survive
metadata retries. Recycle-bin and OS metadata folders are skipped.

0.5.1 reduces work in the channel-control loop: catalog saves run asynchronously
and coalesce, schedule maintenance is reused until due, player health queries
are limited to once a second, and a fast video open avoids a redundant seek.
Phone disconnects no longer print repeated broken-pipe tracebacks.

To update an already migrated Pi, copy only the new software archive from
Windows (the existing Pi catalog and credentials are retained):

```bat
cd /d "C:\Users\pluer\Documents\ChatGPT\roland\channelbox-thinclient"
scp channelbox-standalone.tar.gz channelbox@channelbox.local:~/
```

Then in PuTTY:

```bash
tar -xzf ~/channelbox-standalone.tar.gz -C ~/channelbox-standalone
bash ~/channelbox-standalone/pi/install-standalone.sh
```

From Windows Command Prompt, run `ChannelBox.cmd` to start or refresh the PC preview. Confirm
both app and display show 0.5.31. Native decode speed and SMB seek latency still
depend on the file, decoder and network; the patch does not transcode media.

This release **requires a Pi update**. The old PC-server updater is replaced by
a Pi installer. Keep the old Docker container available until standalone
playback is verified. Only H.264 files enter the playable list.

## Windows PowerShell: prepare and copy

```powershell
Set-Location 'C:\Users\pluer\Documents\ChatGPT\roland\channelbox-thinclient'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Export-Migration.ps1
if ($LASTEXITCODE -eq 0) {
    scp .\channelbox-standalone.tar.gz .\channelbox-migration.tar.gz channelbox@channelbox.local:~/
}
```

Enter the Pi password for SCP. The private migration archive carries the
catalog, pairing, weather ZIP, IR bindings and encrypted SMB credentials/key.
It is excluded from the downloadable source package. Original media and the
old catalog are retained.

Alternatively, `powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Update-Pi.ps1 -Migrate`
performs the copy and opens an interactive SSH installer. Use PuTTY below if
that is your preferred shell.

## Pi: PuTTY as `channelbox` (or your Pi username) at `<pi-ip>`

```bash
umask 077
mkdir -p ~/channelbox-standalone
chmod 700 ~/channelbox-standalone
chmod 600 ~/channelbox-migration.tar.gz
tar -xzf ~/channelbox-standalone.tar.gz -C ~/channelbox-standalone
tar -xzf ~/channelbox-migration.tar.gz -C ~/channelbox-standalone
bash ~/channelbox-standalone/pi/install-standalone.sh
sudo reboot
```

The installer uses sudo and installs Node 22 if needed, mpv/ffprobe and rclone.
It selects the available H.264 decoder and creates the local services. Existing
button, IR and audio settings are kept. First installation imports the catalog;
later updates keep the Pi's own current catalog and assignments.

Downloads are staged on disk in `/var/tmp`. The installer extracts only the
Node executable and license, and reuses an installed Node 22+ runtime. It does
not unpack the development headers, npm or documentation onto the Pi.

If an older installer failed with `No space left on device`, check
`df -h / /tmp /var/tmp`. When the SD card has space but `/tmp` is a small tmpfs,
retry in PuTTY with:

```bash
TMPDIR=/var/tmp bash ~/channelbox-standalone/pi/install-standalone.sh
```

Reboot after the installer reports success. With the current installer, use
`CHANNELBOX_INSTALL_TMPDIR=/path/on/disk` to choose a different staging folder.

If an older installer reports `Cannot find module` for a file that exists in
the bundle, and `ls` reports `Permission denied` under `/opt/channelbox`, repair
the public source permissions and retry in PuTTY:

```bash
chmod -R u=rwX,go=rX ~/channelbox-standalone/app ~/channelbox-standalone/pi
TMPDIR=/var/tmp bash ~/channelbox-standalone/pi/install-standalone.sh && sudo reboot
```

The current installer normalizes installed code to readable permissions after
changing its ownership. Migration data, credentials and configuration remain
private. It checks the bundle and module imports before stopping services.

## Verify and retire Docker

Open **http://&lt;pi-ip&gt;:8778/** (or `http://channelbox-<xxxx>.local:8778/`). App/display should report **0.5.31**. Check a
video, guide 042, channel surfing, power/buttons/IR, and USB or SD folders.
USB/SD playback should work with the PC shut down. SMB playback still needs its
file server. The first boot creates a fresh lineup using H.264 files.

Then run on Windows:

```powershell
Set-Location 'C:\Users\pluer\Documents\ChatGPT\roland\channelbox-thinclient'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\Retire-Docker.ps1
.\ChannelBox.cmd
```

The last command opens the independent PC preview at **http://localhost:8780/**.
No Docker container is created. The Pi remains on port **8778**.

## Later updates

```powershell
Set-Location 'C:\Users\pluer\Documents\ChatGPT\roland\channelbox-thinclient'
.\ChannelBox.cmd -Update
```

The updater transfers the software, runs its Pi installer and refreshes a
running PC preview. It never overwrites an existing Pi catalog with the old
migration data. After editing source, run `python build-package.py` first to
rebuild the transfer bundle.

## Logs and rollback

On the Pi:

```bash
sudo systemctl status channelbox channelbox-client --no-pager -l
sudo journalctl -u channelbox -u channelbox-client -n 80 --no-pager
bash ~/channelbox-standalone/pi/diagnose-pi.sh
```

The installer prints a backup timestamp under `/var/lib/channelbox-backup`.
Before Docker retirement, restore the previous receiver configuration/service
with:

```bash
bash ~/channelbox-standalone/pi/rollback-standalone.sh YYYYMMDD-HHMMSS
```

Use the printed timestamp. The old Docker server must be running for rollback.
No rollback modifies or deletes your media files.
