# Windows development — standalone app

Run **ChannelBox.cmd**. The browser remote stays at **http://localhost:8780/**;
mpv opens video directly on Windows. Docker and the Pi are not required.

Development runs `app/src/server.mjs` with the native player. The Pi runs that
same app with its local HDMI/GPIO worker. Both use the same H.264-only scanner,
show/movie scheduler, approvals, native Lua guide, web keypad and saved-login
logic. Each device has its own file paths and state. Hardware decoding and
physical GPIO/IR remain Pi-specific checks.

`dev-data` is separate from `/var/lib/channelbox` on the Pi and retained legacy
`server-data`. On first use the old catalog is imported; only H.264 is indexed.
SMB passwords are protected for this Windows user. Existing dev catalogs are
filtered when the new app starts.

```powershell
.\Start-Dev.ps1 -Restart
.\Start-Dev.ps1 -Stop
.\Start-Dev.ps1 -CheckOnly
node --test app/test/*.test.mjs
```

The guide uses `app/device/channelbox-guide.lua`; there is no FFmpeg stream or
Python/Pillow renderer. Optional synthetic H.264 test clips can be generated in
Windows development if FFmpeg is installed. Production never launches an encoder.

Install Node.js 22+, mpv and ffprobe. SMB also needs rclone. This working copy
has mpv/rclone in `tools`. Executable overrides: `CHANNELBOX_MPV`,
`CHANNELBOX_FFPROBE`, `CHANNELBOX_RCLONE`.

To deploy edits, rebuild with `python build-package.py`, then run
`ChannelBox.cmd -Update`.
