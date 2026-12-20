# ChannelBox Live TV Bridge for Jellyfin

Exposes ChannelBox's 200-channel live-clock scheduler (80% TV / 20% movies, weighted odds, duplicate prevention, persistent lineup) as an **M3U tuner + XMLTV guide** for an existing **Jellyfin** server.

Unlike the standalone Raspberry Pi Zero 2 W build, this bridge accepts **all video codecs** (HEVC/x265, 10-bit, AV1, H.264, etc.) and uses your server's hardware transcoding (Intel VAAPI/QSV on Ubuntu/HP EliteDesk) to deliver consistent MPEG-TS channels to every Roku, Apple TV, Fire TV, Android TV, phone, and browser connected to Jellyfin.

## Quick install on Ubuntu (e.g. HP EliteDesk)

1. Generate an API key in **Jellyfin → Dashboard → API Keys → +**.
2. Clone the repo and run the installer:

```bash
git clone https://github.com/pluerick/channelbox.git
cd channelbox
sudo bash jellyfin/install-ubuntu.sh --api-key "<YOUR_JELLYFIN_API_KEY>"
```

The installer:
- Checks Node.js 22+ and `/usr/lib/jellyfin-ffmpeg/ffmpeg` (or system `ffmpeg`).
- Auto-detects Intel VAAPI (`/dev/dri/renderD128`) and falls back to software `libx264` if unavailable.
- Installs and starts `channelbox-jellyfin.service` on port `8785` (state saved in `/var/lib/channelbox-jellyfin/state.json`).
- Safely registers the M3U tuner (`http://127.0.0.1:8785/playlist.m3u`) and XMLTV guide (`http://127.0.0.1:8785/guide.xml`) without overwriting existing tuners, then triggers Jellyfin's **Refresh Guide** task.

## Options

- `--jellyfin-url http://127.0.0.1:8096` — Jellyfin base URL
- `--port 8785` — Bridge listen port
- `--hwaccel auto|vaapi|qsv|software|copy` — Video encoder mode (default `auto`)
- `--bitrate 4M` — Target video bitrate for transcoded channels
- `--no-register` — Skip automatic Jellyfin Live TV registration

## Endpoints

- `GET /health` — Status, indexed item count, active streams, `hwAccel`, and ffmpeg path
- `GET /playlist.m3u` — M3U tuner feed (channels `001`–`200`, skipping `042` since Jellyfin provides its own Live TV Guide)
- `GET /guide.xml` — XMLTV EPG feed generated from the live schedule
- `GET /stream/:channel` — Continuous live MPEG-TS stream starting at the channel's exact clock offset
- `POST /sync` — Trigger an immediate library refresh from Jellyfin
- `POST /reset` — Wipe and rebuild the 200-channel lineup
- `POST /register` — Re-run Jellyfin M3U/XMLTV registration and guide refresh
