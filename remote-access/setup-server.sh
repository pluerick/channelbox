#!/usr/bin/env bash
# ChannelBox remote-access setup for Ubuntu / Debian / Raspberry Pi OS media servers.
# Configures Tailscale + a strictly read-only Samba share with zero open router ports.
#
# Interactive usage:
#   curl -fsSL https://raw.githubusercontent.com/pluerick/channelbox/main/remote-access/setup-server.sh | bash
#
# Non-interactive usage:
#   bash setup-server.sh --media-dir /srv/media --share-name channelbox-media --user channelbox
set -euo pipefail

MEDIA_DIR=""
SHARE_NAME="channelbox-media"
SMB_USER="channelbox"
SMB_PASS=""
TS_AUTH_KEY=""
SKIP_TAILSCALE=false

usage() {
  cat <<'EOF'
Usage: setup-server.sh [options]

Options:
  --media-dir PATH     Folder containing your videos (prompted interactively if omitted)
  --share-name NAME    Samba share name (default: channelbox-media)
  --user USER          Read-only Samba username (default: channelbox)
  --password PASS      Samba password (auto-generated if omitted)
  --auth-key KEY       Optional Tailscale auth key (tskey-...) for unattended login
  --skip-tailscale     Configure only the read-only Samba share
  --help               Show this help message
EOF
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --media-dir) MEDIA_DIR="${2:-}"; shift 2 ;;
    --share-name) SHARE_NAME="${2:-}"; shift 2 ;;
    --user) SMB_USER="${2:-}"; shift 2 ;;
    --password) SMB_PASS="${2:-}"; shift 2 ;;
    --auth-key) TS_AUTH_KEY="${2:-}"; shift 2 ;;
    --skip-tailscale) SKIP_TAILSCALE=true; shift ;;
    --help|-h) usage; exit 0 ;;
    *) echo "Unknown option: $1" >&2; usage >&2; exit 2 ;;
  esac
done

prompt_tty() {
  local prompt="$1" default_val="$2" reply=""
  if { true </dev/tty; } 2>/dev/null; then
    read -r -p "$prompt" reply </dev/tty || true
  elif [[ -t 0 ]]; then
    read -r -p "$prompt" reply || true
  fi
  reply="${reply:-$default_val}"
  printf '%s' "$reply"
}

if [[ -z "$MEDIA_DIR" ]]; then
  MEDIA_DIR="$(prompt_tty 'Media directory to share read-only (e.g. /srv/media): ' '')"
fi
if [[ -z "$MEDIA_DIR" ]]; then
  echo 'Error: --media-dir is required.' >&2
  exit 1
fi
[[ -d "$MEDIA_DIR" ]] || { echo "Error: directory does not exist: $MEDIA_DIR" >&2; exit 1; }
MEDIA_DIR="$(cd "$MEDIA_DIR" && pwd)"

if [[ ! "$SHARE_NAME" =~ ^[A-Za-z0-9._-]+$ ]]; then
  echo "Error: share name may only contain letters, numbers, '.', '_', and '-'." >&2
  exit 1
fi
if [[ ! "$SMB_USER" =~ ^[a-z_][a-z0-9_-]*$ ]]; then
  echo "Error: username must match ^[a-z_][a-z0-9_-]*$." >&2
  exit 1
fi
if [[ -n "$TS_AUTH_KEY" && ! "$TS_AUTH_KEY" =~ ^tskey-[A-Za-z0-9._-]+$ ]]; then
  echo "Error: Tailscale auth key must start with tskey-." >&2
  exit 1
fi

if [[ -z "$SMB_PASS" ]]; then
  SMB_PASS="$(python3 - <<'PY'
import secrets, string
alphabet = string.ascii_letters + string.digits
print(''.join(secrets.choice(alphabet) for _ in range(20)))
PY
)"
fi

SUDO="sudo"
if [[ "$(id -u)" == 0 ]]; then
  SUDO=""
else
  sudo -v
fi

TS_IP="<SERVER_TAILSCALE_IP>"
if ! $SKIP_TAILSCALE; then
  echo '==> Step 1/4: Checking Tailscale...'
  if ! command -v tailscale >/dev/null 2>&1; then
    echo 'Installing Tailscale...'
    tmp_ts="$(mktemp /tmp/channelbox-ts-install.XXXXXX.sh)"
    trap 'rm -f -- "$tmp_ts"' EXIT
    curl -4 -fsSL https://tailscale.com/install.sh -o "$tmp_ts"
    $SUDO sh "$tmp_ts"
    rm -f -- "$tmp_ts"
  fi
  $SUDO systemctl enable --now tailscaled.service

  current_ts_ip="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
  if [[ -z "$current_ts_ip" ]]; then
    if [[ -n "$TS_AUTH_KEY" ]]; then
      tmp_key="$(mktemp /tmp/channelbox-ts-key.XXXXXX)"
      chmod 600 "$tmp_key"
      printf '%s\n' "$TS_AUTH_KEY" > "$tmp_key"
      trap 'rm -f -- "$tmp_key"' EXIT
      $SUDO tailscale up --accept-dns=false --auth-key="file:$tmp_key"
      rm -f -- "$tmp_key"
    else
      echo 'Sign in to Tailscale when prompted below:'
      $SUDO tailscale up --accept-dns=false
    fi
    current_ts_ip="$(tailscale ip -4 2>/dev/null | head -n1 || true)"
  fi
  if [[ -n "$current_ts_ip" ]]; then
    TS_IP="$current_ts_ip"
  fi
else
  echo '==> Step 1/4: Skipping Tailscale (--skip-tailscale).'
fi

echo '==> Step 2/4: Installing Samba and creating read-only user...'
if ! command -v smbd >/dev/null 2>&1; then
  $SUDO apt-get update
  $SUDO apt-get install -y samba
fi

if ! id "$SMB_USER" >/dev/null 2>&1; then
  $SUDO useradd --system --no-create-home --shell /usr/sbin/nologin "$SMB_USER"
fi

printf '%s\n%s\n' "$SMB_PASS" "$SMB_PASS" | $SUDO smbpasswd -s -a "$SMB_USER" >/dev/null
$SUDO smbpasswd -e "$SMB_USER" >/dev/null

echo '==> Step 3/4: Checking folder permissions...'
MEDIA_READABLE=true
if ! $SUDO -u "$SMB_USER" test -r "$MEDIA_DIR" 2>/dev/null; then
  MEDIA_READABLE=false
fi

echo "==> Step 4/4: Updating /etc/samba/smb.conf for [$SHARE_NAME]..."
STAMP="$(date +%Y%m%d-%H%M%S)"
$SUDO cp -a /etc/samba/smb.conf "/etc/samba/smb.conf.channelbox-$STAMP.bak"

$SUDO python3 - "$SHARE_NAME" "$MEDIA_DIR" "$SMB_USER" <<'PY'
from pathlib import Path
import re
import sys

share, media_dir, user = sys.argv[1:4]
conf_path = Path('/etc/samba/smb.conf')
text = conf_path.read_text(encoding='utf-8')

begin_marker = f'# BEGIN CHANNELBOX REMOTE SMB ({share})'
end_marker = f'# END CHANNELBOX REMOTE SMB ({share})'
block = (
    f'{begin_marker}\n'
    f'[{share}]\n'
    f'   comment = ChannelBox read-only media\n'
    f'   path = {media_dir}\n'
    f'   browseable = yes\n'
    f'   read only = yes\n'
    f'   writable = no\n'
    f'   guest ok = no\n'
    f'   valid users = {user}\n'
    f'{end_marker}\n'
)

pattern = re.compile(
    re.escape(begin_marker) + r'.*?' + re.escape(end_marker) + r'\n?',
    re.DOTALL,
)
if pattern.search(text):
    text = pattern.sub(block, text)
else:
    if not text.endswith('\n'):
        text += '\n'
    text += '\n' + block

# If bind interfaces only = yes is enabled in [global], ensure tailscale0 is listed.
lines = text.splitlines()
in_global = False
bind_only = False
interfaces_idx = None
for idx, line in enumerate(lines):
    stripped = line.strip()
    if stripped.startswith('[') and stripped.endswith(']'):
        in_global = stripped.lower() == '[global]'
        continue
    if not in_global or stripped.startswith(('#', ';')):
        continue
    if re.match(r'^bind\s+interfaces\s+only\s*=\s*(yes|true|1)\s*$', stripped, re.I):
        bind_only = True
    if re.match(r'^interfaces\s*=', stripped, re.I):
        interfaces_idx = idx

if bind_only and interfaces_idx is not None:
    line = lines[interfaces_idx]
    if 'tailscale0' not in line:
        lines[interfaces_idx] = line.rstrip() + ' tailscale0'
        text = '\n'.join(lines) + '\n'
        print('Added tailscale0 to Samba interfaces line.')
elif bind_only and interfaces_idx is None:
    print('WARNING: bind interfaces only = yes is set, but no interfaces = line was found. Add tailscale0 manually.', file=sys.stderr)

conf_path.write_text(text, encoding='utf-8')
PY

$SUDO testparm -s >/dev/null
$SUDO systemctl enable --now smbd.service
$SUDO systemctl reload smbd.service || $SUDO systemctl restart smbd.service

if command -v ufw >/dev/null 2>&1; then
  if $SUDO ufw status 2>/dev/null | grep -qi '^Status: active'; then
    $SUDO ufw allow in on tailscale0 to any port 445 proto tcp >/dev/null
    echo 'Allowed TCP 445 on tailscale0 in ufw.'
  fi
fi

echo
echo '============================================================'
echo 'ChannelBox remote media server setup complete!'
echo '============================================================'
echo "Share URL : smb://$TS_IP/$SHARE_NAME"
echo "Username  : $SMB_USER"
echo "Password  : $SMB_PASS"
echo "Access    : Read-only (writes blocked by Samba)"
echo "Backup    : /etc/samba/smb.conf.channelbox-$STAMP.bak"
if ! $MEDIA_READABLE; then
  echo
  echo "ACTION NEEDED: user '$SMB_USER' cannot currently read '$MEDIA_DIR'."
  echo "Grant read access (example): sudo usermod -aG $(stat -c '%G' "$MEDIA_DIR") $SMB_USER && sudo systemctl restart smbd"
  echo "Or ensure directory permissions allow read/traverse (o+rX)."
fi
echo
echo 'Recommended Tailscale ACL (https://login.tailscale.com/admin/acls):'
cat <<EOF
{
  "tagOwners": {
    "tag:channelbox": ["autogroup:admin"]
  },
  "acls": [
    {
      "action": "accept",
      "src": ["autogroup:admin"],
      "dst": ["*:*"]
    },
    {
      "action": "accept",
      "src": ["tag:channelbox"],
      "dst": ["$TS_IP:445"]
    }
  ]
}
EOF
echo
echo 'Tip: Generate a reusable auth key tagged "tag:channelbox" in Tailscale Admin'
echo 'so each relative Pi can connect in one paste under Device -> Remote access.'
echo '============================================================'
