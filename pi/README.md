# Standalone Pi app 0.5.26

Run `bash pi/install-standalone.sh` from the extracted full standalone bundle.
The app, player, phone interface and GPIO/IR controls run on this Pi. No PC
server is used. See the top-level UPGRADE.md for migration from the old receiver.

Phone UI: http://channelbox.local:8778 or your Pi IP on port 8778.
Services: channelbox (coordinator), channelbox-client (display/controls).
State: /var/lib/channelbox. Config: /etc/channelbox-client/config.json.

USB volumes are discovered via the restricted read-only media helper. Library
also supports SD folders and SMB with explicit credentials. Only H.264 enters
the index. Check Device for decoder information after first playback.

New metadata probes start after a 15-second startup grace period, yield between
files, and wait for 1.5 seconds without channel controls. Cached metadata does
not wait. HDMI startup has a 20-second IPC readiness window; transient delays
keep the loaded player. Sustained IPC failure still restarts it.
