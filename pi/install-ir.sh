#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
[[ "$EUID" == 0 ]] || { echo 'Run: sudo bash install-ir.sh'; exit 1; }
[[ -f /etc/channelbox-client/config.json ]] || { echo 'Install the ChannelBox Pi receiver first.'; exit 1; }
cb_user="$(systemctl show -p User --value channelbox-client.service)"
[[ -n "$cb_user" && "$cb_user" != root ]] || { echo 'Could not identify the existing receiver service user.'; exit 1; }
apt-get update
apt-get install -y --no-install-recommends ir-keytable
usermod -aG input "$cb_user"
install -m 0644 agent.py infrared.py /opt/channelbox/pi/
install -m 0755 -o root -g root prepare-ir.sh /opt/channelbox-client/prepare-ir.sh
install -d /etc/systemd/system/channelbox-client.service.d
cat > /etc/systemd/system/channelbox-client.service.d/ir.conf <<'EOF'
[Service]
ExecStartPre=+/opt/channelbox-client/prepare-ir.sh
EOF
cat > /etc/systemd/system/channelbox-client.service.d/gpio.conf <<'EOF'
[Service]
WorkingDirectory=/run/channelbox-client
Environment=LG_WD=/run/channelbox-client
Environment=PYTHONUNBUFFERED=1
EOF
cat > /etc/udev/rules.d/70-channelbox-ir.rules <<'EOF'
SUBSYSTEM=="lirc", GROUP="input", MODE="0660"
EOF
cb_boot=/boot/firmware/config.txt
[[ -f "$cb_boot" ]] || cb_boot=/boot/config.txt
if [[ ! -f "${cb_boot}.before-channelbox-ir" ]]; then cp -- "$cb_boot" "${cb_boot}.before-channelbox-ir"; fi
python3 - "$cb_boot" <<'PY'
from pathlib import Path
import re,sys
p=Path(sys.argv[1]); text=p.read_text()
active=[line.strip().split('#',1)[0].strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith('#')]
overlays=[line for line in active if re.match(r'dtoverlay\s*=\s*gpio-ir(?:,|$)',line)]
if overlays and any(not re.search(r'(?:,\s*)gpio_pin\s*=\s*23(?:,|$)',line) for line in overlays):
    raise SystemExit('An existing gpio-ir overlay uses a different pin. Set it to gpio_pin=23 manually before retrying.')
section='all'; global_overlay=False
for line in active:
    if line.startswith('[') and line.endswith(']'): section=line[1:-1].strip()
    elif line in overlays and section=='all': global_overlay=True
if not global_overlay:
    p.write_text(text.rstrip()+'\n\n[all]\n# ChannelBox 38 kHz IR receiver, physical pin 16\ndtoverlay=gpio-ir,gpio_pin=23\n')
PY
udevadm control --reload-rules
udevadm trigger --subsystem-match=lirc
systemctl daemon-reload
systemctl restart channelbox-client.service
echo 'IR support installed. Reboot once: sudo reboot'
echo 'Then open Remote > Infrared remote on your phone. Enable IR and learn the three buttons.'
