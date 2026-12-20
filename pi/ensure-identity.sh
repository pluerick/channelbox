#!/usr/bin/env bash
# Assign a unique channelbox-XXXX hostname per Raspberry Pi and reset cloned state on first boot.
set -euo pipefail

force=0
keep_hostname=0
dry_run=0
serial_file=/sys/firmware/devicetree/base/serial-number
cpuinfo_file=/proc/cpuinfo
machine_id_file=/etc/machine-id
hostname_file=/etc/hostname
hosts_file=/etc/hosts
board_serial_file=/etc/channelbox-client/board-serial
firstboot_file=/etc/channelbox-client/.firstboot
state_file=/var/lib/channelbox/state.json

while (( $# > 0 )); do
  case "$1" in
    --force) force=1 ;;
    --keep-hostname) keep_hostname=1 ;;
    --dry-run) dry_run=1 ;;
    --serial-file) serial_file="$2"; shift ;;
    --cpuinfo-file) cpuinfo_file="$2"; shift ;;
    --machine-id-file) machine_id_file="$2"; shift ;;
    --hostname-file) hostname_file="$2"; shift ;;
    --hosts-file) hosts_file="$2"; shift ;;
    --board-serial-file) board_serial_file="$2"; shift ;;
    --firstboot-file) firstboot_file="$2"; shift ;;
    --state-file) state_file="$2"; shift ;;
    *) echo "Unknown option: $1" >&2; exit 2 ;;
  esac
  shift
done

read_board_serial() {
  local raw=''
  if [[ -r "$serial_file" ]]; then
    raw="$(tr -d '\0[:space:]' < "$serial_file" 2>/dev/null || true)"
  fi
  if [[ -z "$raw" && -r "$cpuinfo_file" ]]; then
    raw="$(awk -F': *' '/^Serial[[:space:]]*:/ {print $2; exit}' "$cpuinfo_file" 2>/dev/null | tr -d '[:space:]' || true)"
  fi
  if [[ -z "$raw" && -r "$machine_id_file" ]]; then
    raw="$(tr -d '[:space:]' < "$machine_id_file" 2>/dev/null || true)"
  fi
  printf '%s' "$raw" | tr '[:upper:]' '[:lower:]'
}

board_serial="$(read_board_serial)"
hex_only="${board_serial//[^0-9a-f]/}"
if (( ${#hex_only} >= 4 )); then
  suffix="${hex_only: -4}"
else
  suffix="setup"
fi
target_hostname="channelbox-$suffix"

current_hostname=''
if [[ -r "$hostname_file" ]]; then
  current_hostname="$(tr -d '[:space:]' < "$hostname_file" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
elif [[ "$dry_run" -eq 0 ]]; then
  current_hostname="$(hostname -s 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
fi

recorded_serial=''
if [[ -r "$board_serial_file" ]]; then
  recorded_serial="$(tr -d '[:space:]' < "$board_serial_file" 2>/dev/null | tr '[:upper:]' '[:lower:]' || true)"
fi

is_firstboot=0
if [[ -e "$firstboot_file" ]]; then
  is_firstboot=1
fi

should_rename=0
if (( keep_hostname == 0 )); then
  if (( force == 1 || is_firstboot == 1 )); then
    should_rename=1
  elif [[ -n "$recorded_serial" && -n "$board_serial" && "$recorded_serial" != "$board_serial" ]]; then
    should_rename=1
  elif [[ ( "$current_hostname" == "raspberrypi" || "$current_hostname" == "channelbox" || "$current_hostname" == "localhost" || -z "$current_hostname" ) && ! -e "$state_file" ]]; then
    should_rename=1
  fi
fi

new_hostname="$current_hostname"
if (( should_rename == 1 && ${#target_hostname} > 0 )) && [[ "$current_hostname" != "$target_hostname" ]]; then
  new_hostname="$target_hostname"
  printf '%s\n' "$new_hostname" > "$hostname_file"
  python3 - "$hosts_file" "$new_hostname" "$current_hostname" <<'PY'
from pathlib import Path
import re, sys

hosts_path = Path(sys.argv[1])
new_host, old_host = sys.argv[2], sys.argv[3]
lines = hosts_path.read_text(encoding='utf-8').splitlines() if hosts_path.exists() else ['127.0.0.1\tlocalhost']
updated = False
out = []
for line in lines:
    stripped = line.strip()
    if stripped and not stripped.startswith('#') and re.match(r'^127\.0\.1\.1\b', stripped):
        out.append(f'127.0.1.1\t{new_host}')
        updated = True
    elif old_host and old_host not in ('localhost', new_host) and stripped.startswith('127.0.1.1'):
        out.append(f'127.0.1.1\t{new_host}')
        updated = True
    else:
        out.append(line)
if not updated:
    out.append(f'127.0.1.1\t{new_host}')
hosts_path.write_text('\n'.join(out) + '\n', encoding='utf-8')
PY
  if (( dry_run == 0 )); then
    if command -v hostnamectl >/dev/null 2>&1; then
      hostnamectl set-hostname "$new_hostname" 2>/dev/null || hostname "$new_hostname" 2>/dev/null || true
    else
      hostname "$new_hostname" 2>/dev/null || true
    fi
    if command -v systemctl >/dev/null 2>&1 && systemctl is-active --quiet avahi-daemon 2>/dev/null; then
      systemctl restart avahi-daemon 2>/dev/null || true
    fi
  fi
fi

if [[ -n "$board_serial" ]]; then
  mkdir -p "$(dirname "$board_serial_file")"
  printf '%s\n' "$board_serial" > "$board_serial_file"
fi

if (( dry_run == 0 )); then
  data_dir="$(dirname "$state_file")"
  if (( is_firstboot == 1 )); then
    # Expand root partition & ext4 filesystem online to fill the target SD card
    # (safe no-op if the card is already expanded).
    if command -v growpart >/dev/null 2>&1 && command -v resize2fs >/dev/null 2>&1; then
      root_src="$(findmnt -n -o SOURCE / 2>/dev/null || true)"
      if [[ "$root_src" =~ ^(/dev/mmcblk[0-9]+)p([0-9]+)$ ]]; then
        growpart "${BASH_REMATCH[1]}" "${BASH_REMATCH[2]}" >/dev/null 2>&1 || true
        resize2fs "$root_src" >/dev/null 2>&1 || true
      fi
    fi
    rm -f "$state_file" "$data_dir/catalog.json" "$data_dir"/credentials* "$firstboot_file"
    node_bin=/opt/channelbox-node/bin/node
    if [[ ! -x "$node_bin" ]]; then
      node_bin="$(command -v node || true)"
    fi
    if [[ -n "$node_bin" && -x "$node_bin" && -f /opt/channelbox/app/scripts/configure-device.mjs ]]; then
      "$node_bin" /opt/channelbox/app/scripts/configure-device.mjs "$data_dir" /etc/channelbox-client/config.json '' '' true
    fi
  fi
  if [[ -d "$data_dir" ]]; then
    chown --reference="$data_dir" "$data_dir"/*.json "$data_dir"/*.bak 2>/dev/null || true
  fi
  client_dir=/etc/channelbox-client
  if [[ -d "$client_dir" ]]; then
    chown --reference="$client_dir" "$client_dir"/config.json "$client_dir"/config.json.bak 2>/dev/null || true
    chmod 0600 "$client_dir"/config.json "$client_dir"/config.json.bak 2>/dev/null || true
  fi
  chmod 0600 "$state_file" "$state_file.bak" 2>/dev/null || true
fi

echo "hostname=${new_hostname:-$target_hostname} serial=${board_serial:-unknown} renamed=$should_rename"
