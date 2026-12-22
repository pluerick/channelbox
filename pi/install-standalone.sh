#!/usr/bin/env bash
set -euo pipefail
cb_root="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
for cb_required in app/package.json app/src/server.mjs app/scripts/configure-device.mjs app/scripts/make-demo.mjs pi/agent.py pi/guide_stream.py pi/infrared.py pi/channelbox-overlay.lua app/device/channelbox-guide.lua pi/media-helper.py pi/smb-helper.py pi/prepare-ir.sh pi/wifi-setup.py pi/ensure-identity.sh pi/prepare-image.sh pi/update-helper.py pi/power-helper.py pi/tailscale-helper.py; do
  [[ -s "$cb_root/$cb_required" ]] || { echo "Incomplete installation bundle: missing $cb_required. Copy and extract the current channelbox-standalone.tar.gz, then retry. Existing services were not stopped."; exit 1; }
done
if [[ "$(id -u)" == 0 ]]; then
  [[ -n "${CHANNELBOX_SERVICE_USER:-}" && "$CHANNELBOX_SERVICE_USER" != root ]] || { echo 'Run as your normal Pi user; the installer uses sudo.'; exit 1; }
  cb_user="$CHANNELBOX_SERVICE_USER"
  cb_group="$(id -gn "$cb_user")"
  cb_user_home="$(getent passwd "$cb_user" | cut -d: -f6)"
else
  cb_user="$(id -un)"; cb_group="$(id -gn)"; cb_user_home="$HOME"
  sudo -v
fi
[[ "$(uname -m)" == aarch64 ]] || { echo 'Use Raspberry Pi OS Lite 64-bit.'; exit 1; }
cb_pkgs=(mpv ffmpeg python3 python3-gpiozero python3-lgpio curl ca-certificates xz-utils unzip avahi-daemon alsa-utils libgl1-mesa-dri libegl-mesa0 libgbm1 libgles2 exfatprogs ntfs-3g cifs-utils ir-keytable fonts-dejavu-core)
cb_missing=()
for cb_pkg in "${cb_pkgs[@]}"; do
  dpkg-query -W -f='${Status}\n' "$cb_pkg" 2>/dev/null | grep -q '^install ok installed$' || cb_missing+=("$cb_pkg")
done
if [[ ! -x /usr/sbin/dnsmasq ]] && ! dpkg-query -W -f='${Status}\n' dnsmasq-base 2>/dev/null | grep -q '^install ok installed$'; then
  cb_missing+=(dnsmasq-base)
fi
if (( ${#cb_missing[@]} > 0 )); then
  sudo apt-get update
  sudo apt-get install -y --no-install-recommends "${cb_missing[@]}"
fi
# /tmp can be a ~200 MiB RAM disk on a Zero 2 W. Stage downloads on disk.
cb_temp_base="${CHANNELBOX_INSTALL_TMPDIR:-/var/tmp}"
[[ -d "$cb_temp_base" && -w "$cb_temp_base" ]] || { echo "Installer staging directory is not writable: $cb_temp_base"; exit 1; }
cb_temp="$(mktemp -d "$cb_temp_base/channelbox-install.XXXXXXXX")"; trap 'rm -rf -- "$cb_temp"' EXIT
cb_node=''
for cb_candidate in "$(command -v node || true)" /opt/channelbox-node/bin/node; do
  if [[ -n "$cb_candidate" && -x "$cb_candidate" ]] && "$cb_candidate" -e 'process.exit(Number(process.versions.node.split(".")[0])>=22?0:1)'; then
    cb_node="$cb_candidate"; break
  fi
done
if [[ -z "$cb_node" ]]; then
  python3 - "$cb_temp" /opt <<'PY'
import os,shutil,sys
staging,target=sys.argv[1:]
same=os.stat(staging).st_dev==os.stat(target).st_dev
for folder,required in [(staging,448 if same else 256),(target,448 if same else 192)]:
    if shutil.disk_usage(folder).free < required*1024*1024:
        raise SystemExit(f'Node installation needs {required} MiB free on {folder}. Check df -h / /var/tmp. Use CHANNELBOX_INSTALL_TMPDIR to choose another disk folder.')
PY
  curl -fsSL https://nodejs.org/dist/latest-v22.x/SHASUMS256.txt -o "$cb_temp/SHASUMS256.txt"
  cb_archive="$(awk '$2 ~ /^node-v22\.[0-9]+\.[0-9]+-linux-arm64.tar.xz$/ {print $2;exit}' "$cb_temp/SHASUMS256.txt")"
  [[ "$cb_archive" =~ ^node-v22\.[0-9]+\.[0-9]+-linux-arm64.tar.xz$ ]] || { echo 'Node release manifest was invalid'; exit 1; }
  curl -fsSL "https://nodejs.org/dist/latest-v22.x/$cb_archive" -o "$cb_temp/$cb_archive"
  (cd "$cb_temp"; awk -v name="$cb_archive" '$2==name {print}' SHASUMS256.txt | sha256sum -c -)
  cb_node_prefix="${cb_archive%.tar.xz}"
  mkdir "$cb_temp/node"
  tar -xJf "$cb_temp/$cb_archive" --strip-components=1 -C "$cb_temp/node" "$cb_node_prefix/bin/node" "$cb_node_prefix/LICENSE"
  sudo install -d -m 0755 /opt/channelbox-node/bin
  sudo install -m 0755 "$cb_temp/node/bin/node" /opt/channelbox-node/bin/node
  sudo install -m 0644 "$cb_temp/node/LICENSE" /opt/channelbox-node/LICENSE
  rm -f -- "$cb_temp/$cb_archive" "$cb_temp/node/bin/node" "$cb_temp/node/LICENSE"
  cb_node=/opt/channelbox-node/bin/node
fi
if ! command -v rclone >/dev/null; then
  cb_rclone=rclone-v1.76.0-linux-arm64.zip
  curl -fsSL https://downloads.rclone.org/v1.76.0/SHA256SUMS -o "$cb_temp/SHA256SUMS"
  curl -fsSL "https://downloads.rclone.org/v1.76.0/$cb_rclone" -o "$cb_temp/$cb_rclone"
  (cd "$cb_temp"; awk -v name="$cb_rclone" '$2==name || $2=="*"name {print}' SHA256SUMS | sha256sum -c -)
  unzip -q "$cb_temp/$cb_rclone" -d "$cb_temp"
  sudo install -m 0755 "$cb_temp/rclone-v1.76.0-linux-arm64/rclone" /usr/local/bin/rclone
fi
if ! command -v tailscale >/dev/null; then
  echo 'Installing Tailscale for optional remote access...'
  curl -4 -fsSL https://tailscale.com/install.sh -o "$cb_temp/tailscale-install.sh"
  sudo sh "$cb_temp/tailscale-install.sh"
  rm -f -- "$cb_temp/tailscale-install.sh"
fi
"$cb_node" --check "$cb_root/app/src/server.mjs"
"$cb_node" --input-type=module - "$cb_root" <<'JS'
import path from 'node:path';
import {pathToFileURL} from 'node:url';
for(const file of ['app/src/server.mjs','app/scripts/configure-device.mjs']){
  await import(pathToFileURL(path.join(process.argv[2],file)));
}
JS
cb_fresh_config=false
if [[ ! -f /etc/channelbox-client/config.json ]]; then cb_fresh_config=true; fi
cb_stamp="$(date +%Y%m%d-%H%M%S)"
sudo install -d -m 0700 -o "$cb_user" -g "$cb_group" /var/lib/channelbox /etc/channelbox-client
sudo install -d -m 0700 "/var/lib/channelbox-backup/$cb_stamp"
for cb_file in /etc/channelbox-client/config.json /etc/systemd/system/channelbox-client.service /boot/firmware/config.txt /boot/firmware/cmdline.txt; do
  if [[ -f "$cb_file" ]]; then sudo cp -a "$cb_file" "/var/lib/channelbox-backup/$cb_stamp/"; fi
done
if [[ -d /etc/systemd/system/channelbox-client.service.d ]]; then sudo cp -a /etc/systemd/system/channelbox-client.service.d "/var/lib/channelbox-backup/$cb_stamp/"; fi
if [[ -f "$cb_root/migration/state.json" && ! -f /var/lib/channelbox/state.json ]]; then
  chmod -R go-rwx "$cb_root/migration"
  sudo cp -a "$cb_root/migration/." /var/lib/channelbox/
  sudo chown -R "$cb_user:$cb_group" /var/lib/channelbox
fi
for cb_group_name in video render audio input tty gpio; do
  if getent group "$cb_group_name" >/dev/null; then sudo usermod -aG "$cb_group_name" "$cb_user"; fi
done
mkdir -p "$cb_user_home/Media"
sudo chown "$cb_user:$cb_group" "$cb_user_home/Media"
sudo systemctl stop channelbox-client.service 2>/dev/null || true
sudo systemctl stop channelbox.service 2>/dev/null || true
sudo install -d -m 0755 /opt/channelbox/app /opt/channelbox/pi /opt/channelbox-client
sudo cp -a "$cb_root/app/." /opt/channelbox/app/
sudo cp -a "$cb_root/pi/." /opt/channelbox/pi/
sudo chown -R root:root /opt/channelbox
# Extraction under umask 077 creates private directories/files. Public code
# must remain readable by the service user after ownership changes to root.
sudo find /opt/channelbox -type d -exec chmod 0755 {} +
sudo find /opt/channelbox -type f -exec chmod 0644 {} +
sudo chmod 0755 /opt/channelbox/pi/media-helper.py /opt/channelbox/pi/smb-helper.py /opt/channelbox/pi/wifi-setup.py /opt/channelbox/pi/ensure-identity.sh /opt/channelbox/pi/prepare-image.sh /opt/channelbox/pi/shrink-image.sh /opt/channelbox/pi/update-helper.py /opt/channelbox/pi/power-helper.py /opt/channelbox/pi/tailscale-helper.py
sudo install -m 0755 "$cb_root/pi/prepare-ir.sh" /opt/channelbox-client/prepare-ir.sh
cb_decoder=''; cb_hwdec='auto-safe'
cb_hwdec_help="$(mpv --hwdec=help 2>/dev/null || true)"
if [[ "$cb_hwdec_help" == *v4l2m2m\ * && "$cb_hwdec_help" == *v4l2m2m-copy* ]]; then
  cb_hwdec='v4l2m2m,v4l2m2m-copy'
elif [[ "$cb_hwdec_help" == *v4l2m2m-copy* ]]; then
  cb_hwdec='v4l2m2m-copy'
elif mpv --vd=help 2>/dev/null | python3 -c 'import sys;sys.exit(0 if "h264_v4l2m2m" in sys.stdin.read() else 1)'; then
  cb_decoder='lavc:h264_v4l2m2m,lavc:h264'
fi
sudo /opt/channelbox/pi/ensure-identity.sh
"$cb_node" /opt/channelbox/app/scripts/configure-device.mjs /var/lib/channelbox /etc/channelbox-client/config.json "$cb_decoder" "$cb_hwdec" "$cb_fresh_config"
sudo chown -R "$cb_user:$cb_group" /var/lib/channelbox /etc/channelbox-client
printf '%s ALL=(root) NOPASSWD: /opt/channelbox/pi/media-helper.py, /opt/channelbox/pi/smb-helper.py, /opt/channelbox/pi/update-helper.py, /opt/channelbox/pi/power-helper.py, /opt/channelbox/pi/tailscale-helper.py\n' "$cb_user" > "$cb_temp/sudoers"
sudo visudo -cf "$cb_temp/sudoers"
sudo install -m 0440 "$cb_temp/sudoers" /etc/sudoers.d/channelbox-media
sudo /opt/channelbox/pi/media-helper.py
sudo tee /etc/systemd/system/channelbox.service >/dev/null <<EOF
[Unit]
Description=ChannelBox standalone library, schedule and phone interface
After=network.target channelbox-identity.service
[Service]
User=$cb_user
Group=$cb_group
WorkingDirectory=/var/lib/channelbox
Environment=HOME=$cb_user_home
Environment=CHANNELBOX_DEVICE=1
Environment=CHANNELBOX_DATA=/var/lib/channelbox
Environment=CHANNELBOX_RUNTIME=/run/channelbox-core
Environment=CHANNELBOX_HOST=127.0.0.1
Environment=CHANNELBOX_PORT=8779
Environment="NODE_OPTIONS=--max-old-space-size=96 --dns-result-order=ipv4first --no-network-family-autoselection"
Environment=MALLOC_ARENA_MAX=2
Environment=MALLOC_TRIM_THRESHOLD_=131072
RuntimeDirectory=channelbox-core
RuntimeDirectoryMode=0700
ExecStart=$cb_node /opt/channelbox/app/src/server.mjs
Restart=always
RestartSec=3
KillMode=control-group
TimeoutStopSec=10
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/channelbox-identity.service >/dev/null <<EOF
[Unit]
Description=Assign unique ChannelBox hostname and initialize cloned SD cards
DefaultDependencies=no
After=local-fs.target systemd-udev-settle.service
Before=network-pre.target avahi-daemon.service channelbox.service channelbox-wifi-setup.service
Wants=network-pre.target
[Service]
Type=oneshot
ExecStart=/opt/channelbox/pi/ensure-identity.sh
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/channelbox-wifi-setup.service >/dev/null <<EOF
[Unit]
Description=ChannelBox Wi-Fi Setup Hotspot and captive portal
Wants=NetworkManager.service avahi-daemon.service
After=NetworkManager.service channelbox-identity.service
[Service]
Type=simple
Environment=PATH=/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/bin/python3 /opt/channelbox/pi/wifi-setup.py
Restart=always
RestartSec=3
[Install]
WantedBy=multi-user.target
EOF
sudo tee /etc/systemd/system/channelbox-client.service >/dev/null <<EOF
[Unit]
Description=ChannelBox standalone HDMI display, buttons and IR
Requires=channelbox.service
After=channelbox.service systemd-user-sessions.service
Conflicts=getty@tty1.service
[Service]
User=$cb_user
Group=$cb_group
PAMName=login
WorkingDirectory=/run/channelbox-client
Environment=HOME=$cb_user_home
Environment=GPIOZERO_PIN_FACTORY=lgpio
Environment=LG_WD=/run/channelbox-client
Environment=PYTHONUNBUFFERED=1
Environment=MALLOC_ARENA_MAX=2
Environment=MALLOC_TRIM_THRESHOLD_=131072
RuntimeDirectory=channelbox-client
RuntimeDirectoryMode=0700
TTYPath=/dev/tty1
StandardInput=tty
StandardOutput=journal
StandardError=journal
TTYReset=yes
TTYVHangup=yes
TTYVTDisallocate=yes
ExecStartPre=+/opt/channelbox-client/prepare-ir.sh
ExecStart=/usr/bin/python3 /opt/channelbox/pi/agent.py
Restart=always
RestartSec=3
KillMode=control-group
TimeoutStopSec=10
[Install]
WantedBy=multi-user.target
EOF
if [[ -d /etc/NetworkManager/conf.d ]]; then
  printf '[connection]\nwifi.powersave = 2\n' | sudo tee /etc/NetworkManager/conf.d/channelbox-wifi-powersave.conf >/dev/null
fi
sudo install -d -m 0755 /etc/udev/rules.d
printf 'SUBSYSTEM=="lirc", GROUP="input", MODE="0660"\n' | sudo tee /etc/udev/rules.d/70-channelbox-ir.rules >/dev/null
sudo udevadm control --reload-rules 2>/dev/null || true
sudo udevadm trigger --subsystem-match=lirc 2>/dev/null || true
cb_boot=/boot/firmware/config.txt
[[ -f "$cb_boot" ]] || cb_boot=/boot/config.txt
if [[ -f "$cb_boot" ]]; then
  sudo python3 - "$cb_boot" <<'PY'
from pathlib import Path
import re, sys

p = Path(sys.argv[1])
text = p.read_text(encoding='utf-8')
lines = text.splitlines()
changed = False

# Ensure vc4-kms-v3d sets cma-size=184549376 without touching unrelated lines.
out = []
saw_vc4 = False
saw_gpumem = False
for line in lines:
    stripped = line.split('#', 1)[0].strip()
    if re.match(r'^dtoverlay\s*=\s*vc4-kms-v3d(?:\s*,|\s*$)', stripped):
        saw_vc4 = True
        if 'cma-' not in stripped:
            out.append('dtoverlay=vc4-kms-v3d,cma-size=184549376')
            changed = True
            continue
    elif re.match(r'^gpu_mem\s*=', stripped):
        saw_gpumem = True
        if stripped != 'gpu_mem=64':
            out.append('gpu_mem=64')
            changed = True
            continue
    out.append(line)

lines = out
if not saw_gpumem:
    lines.append('gpu_mem=64')
    changed = True
if not saw_vc4:
    lines.append('dtoverlay=vc4-kms-v3d,cma-size=184549376')
    changed = True

active = [line.strip().split('#', 1)[0].strip() for line in lines if line.strip() and not line.lstrip().startswith('#')]
overlays = [line for line in active if re.match(r'^dtoverlay\s*=\s*gpio-ir(?:,|$)', line)]
if overlays and any(not re.search(r'(?:,\s*)gpio_pin\s*=\s*23(?:,|$)', line) for line in overlays):
    print('Note: existing gpio-ir overlay uses a different pin; keeping existing overlay.', file=sys.stderr)
else:
    section = 'all'
    global_overlay = False
    for line in active:
        if line.startswith('[') and line.endswith(']'):
            section = line[1:-1].strip()
        elif line in overlays and section == 'all':
            global_overlay = True
    if not global_overlay:
        lines.extend(['', '[all]', '# ChannelBox 38 kHz IR receiver, physical pin 16', 'dtoverlay=gpio-ir,gpio_pin=23'])
        changed = True

if changed:
    p.write_text('\n'.join(lines).rstrip() + '\n', encoding='utf-8')
PY
fi
cb_cmdline=/boot/firmware/cmdline.txt
[[ -f "$cb_cmdline" ]] || cb_cmdline=/boot/cmdline.txt
if [[ -f "$cb_cmdline" ]]; then
  sudo python3 - "$cb_cmdline" <<'PY'
from pathlib import Path
import sys
p = Path(sys.argv[1])
tokens = p.read_text(encoding='utf-8').strip().split()
if not any(t.startswith('video=HDMI-A-1:') for t in tokens):
    tokens.append('video=HDMI-A-1:1920x1080@60D')
    p.write_text(' '.join(tokens) + '\n', encoding='utf-8')
PY
fi
sudo install -d -m 0755 /etc/systemd/zram-generator.conf.d /etc/sysctl.d /etc/systemd/journald.conf.d /etc/systemd/system.conf.d
printf '[zram0]\nzram-size = 192\ncompression-algorithm = lz4\n' | sudo tee /etc/systemd/zram-generator.conf.d/90-channelbox-lz4.conf >/dev/null
printf 'vm.swappiness=20\nvm.vfs_cache_pressure=150\n' | sudo tee /etc/sysctl.d/90-channelbox-vm.conf >/dev/null
sudo sysctl -p /etc/sysctl.d/90-channelbox-vm.conf >/dev/null 2>&1 || true
printf '[Journal]\nStorage=persistent\nSystemMaxUse=32M\n' | sudo tee /etc/systemd/journald.conf.d/90-channelbox-persistent.conf >/dev/null
printf '[Manager]\nRuntimeWatchdogSec=15s\n' | sudo tee /etc/systemd/system.conf.d/90-channelbox-watchdog.conf >/dev/null
cb_ts_changed=false
if command -v tailscale >/dev/null; then
  cb_ts_dropin=/etc/systemd/system/tailscaled.service.d/channelbox-memory.conf
  printf '[Service]\nEnvironment="GOMEMLIMIT=32MiB"\nEnvironment="GOGC=25"\n' > "$cb_temp/tailscale-memory.conf"
  if [[ ! -f "$cb_ts_dropin" ]] || ! cmp -s "$cb_temp/tailscale-memory.conf" "$cb_ts_dropin"; then
    sudo install -d -m 0755 /etc/systemd/system/tailscaled.service.d
    sudo install -m 0644 "$cb_temp/tailscale-memory.conf" "$cb_ts_dropin"
    cb_ts_changed=true
  fi
fi
for cb_timer in apt-daily.timer apt-daily-upgrade.timer; do
  sudo systemctl disable --now "$cb_timer" 2>/dev/null || true
done
sudo systemctl disable --now bluetooth.service 2>/dev/null || true
sudo /usr/sbin/iw dev wlan0 set power_save off 2>/dev/null || true
sudo systemctl daemon-reload
if command -v tailscale >/dev/null; then
  sudo systemctl enable --now tailscaled.service 2>/dev/null || true
  if $cb_ts_changed; then
    sudo systemctl restart tailscaled.service 2>/dev/null || true
  fi
fi
sudo systemctl enable --now avahi-daemon channelbox-identity.service channelbox-wifi-setup.service channelbox.service channelbox-client.service
sudo systemctl restart channelbox-wifi-setup.service 2>/dev/null || true
python3 - <<'PY'
import json,time,urllib.request
for attempt in range(30):
    try:
        with urllib.request.urlopen('http://127.0.0.1:8779/api/health',timeout=2) as response:
            state=json.load(response)
        if state.get('mode')=='standalone-pi' and state.get('version')=='0.5.31':break
    except OSError:pass
    time.sleep(1)
else:raise SystemExit('The local app did not start. Check journalctl -u channelbox -u channelbox-client.')
PY
echo "Standalone app installed. Phone: http://$(hostname).local:8778 or your Pi IP:8778"
echo "Decoder preference: ${cb_decoder:-automatic} / $cb_hwdec. Existing buttons and IR assignments were retained."
echo "Previous service/config backup: /var/lib/channelbox-backup/$cb_stamp"
