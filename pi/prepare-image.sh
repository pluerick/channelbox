#!/usr/bin/env bash
# Prepare a ChannelBox Pi SD card to be cloned as a reusable golden image.
set -euo pipefail
[[ "$EUID" == 0 ]] || { echo 'Run with sudo: sudo bash /opt/channelbox/pi/prepare-image.sh'; exit 1; }

systemctl stop channelbox-wifi-setup.service channelbox-client.service channelbox.service 2>/dev/null || true

# Clear saved Wi-Fi credentials (NetworkManager, Netplan, and Raspberry Pi OS Trixie cloud-init)
# so the cloned Pi opens Setup Hotspot on first boot.
rm -f /etc/NetworkManager/system-connections/*.nmconnection 2>/dev/null || true
rm -f /run/NetworkManager/system-connections/*wlan*.nmconnection 2>/dev/null || true
rm -f /etc/NetworkManager/dnsmasq-shared.d/channelbox-captive.conf 2>/dev/null || true
for netplan_file in /etc/netplan/*.yaml; do
  [[ -f "$netplan_file" ]] || continue
  if grep -q 'wifis:' "$netplan_file" 2>/dev/null; then
    rm -f "$netplan_file"
  fi
done
rm -f /boot/firmware/network-config /boot/network-config 2>/dev/null || true
if [[ -d /etc/cloud/cloud.cfg.d ]]; then
  printf 'network: {config: disabled}\n' > /etc/cloud/cloud.cfg.d/99-channelbox-no-network.cfg
fi

# Remove device-specific pairing codes, catalog, schedules, and SMB vault secrets.
rm -rf /var/lib/channelbox/* /var/lib/channelbox-backup/* 2>/dev/null || true

# Reset Tailscale node identity so cloned SD cards never share a Tailscale login or IP.
if command -v tailscale >/dev/null 2>&1; then
  tailscale logout 2>/dev/null || true
fi
systemctl stop tailscaled.service 2>/dev/null || true
rm -rf /var/lib/tailscale/* /run/channelbox-tailscale/* /tmp/tailscale-up.log 2>/dev/null || true

# Clear apt package cache and trim old journals so the shrunk golden image stays small.
apt-get clean 2>/dev/null || true
rm -rf /var/cache/apt/archives/*.deb /var/tmp/channelbox-install.* 2>/dev/null || true
journalctl --vacuum-size=4M 2>/dev/null || true

# Force fresh hostname (channelbox-XXXX) and new pairing identity on next boot.
rm -f /etc/channelbox-client/board-serial
install -d -m 0755 /etc/channelbox-client
touch /etc/channelbox-client/.firstboot
printf 'channelbox\n' > /etc/hostname
hostnamectl set-hostname channelbox 2>/dev/null || hostname channelbox 2>/dev/null || true

echo 'This SD card is ready to clone as a ChannelBox golden image.'
echo 'Power off now without rebooting on this Pi: sudo poweroff'
echo 'After reading the .img file, shrink it once on Ubuntu/WSL with: sudo bash pi/shrink-image.sh <source.img> <golden.img>'
