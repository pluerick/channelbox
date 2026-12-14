#!/usr/bin/env bash
set -euo pipefail
cb_stamp="${1:-}"
[[ "$cb_stamp" =~ ^[0-9]{8}-[0-9]{6}$ ]] || { echo 'Pass the backup timestamp printed by the installer.'; exit 1; }
cb_backup="/var/lib/channelbox-backup/$cb_stamp"
sudo test -f "$cb_backup/config.json"
sudo test -f "$cb_backup/channelbox-client.service"
sudo systemctl stop channelbox-client channelbox
sudo cp -a "$cb_backup/config.json" /etc/channelbox-client/config.json
sudo cp -a "$cb_backup/channelbox-client.service" /etc/systemd/system/channelbox-client.service
sudo systemctl disable channelbox
sudo systemctl daemon-reload
sudo systemctl enable --now channelbox-client
echo 'Previous receiver restored. It needs the previous Docker server to remain available.'
