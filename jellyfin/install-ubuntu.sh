#!/usr/bin/env bash
set -euo pipefail

# Installer for the ChannelBox Jellyfin Live TV bridge on Ubuntu (e.g. HP EliteDesk).
API_KEY="${JELLYFIN_API_KEY:-}"
JELLYFIN_URL="${JELLYFIN_URL:-http://127.0.0.1:8096}"
BRIDGE_PORT="${BRIDGE_PORT:-8785}"
HWACCEL="${CHANNELBOX_HWACCEL:-auto}"
BITRATE="${CHANNELBOX_BITRATE:-4M}"
NO_REGISTER=false

while [[ $# -gt 0 ]]; do
  case "$1" in
    --api-key) API_KEY="$2"; shift 2 ;;
    --jellyfin-url) JELLYFIN_URL="$2"; shift 2 ;;
    --port) BRIDGE_PORT="$2"; shift 2 ;;
    --hwaccel) HWACCEL="$2"; shift 2 ;;
    --bitrate) BITRATE="$2"; shift 2 ;;
    --no-register) NO_REGISTER=true; shift ;;
    -h|--help)
      echo "Usage: sudo bash jellyfin/install-ubuntu.sh --api-key <KEY> [--jellyfin-url http://127.0.0.1:8096] [--port 8785] [--hwaccel auto|vaapi|qsv|software|copy] [--bitrate 4M] [--no-register]"
      exit 0
      ;;
    *) echo "Unknown option: $1"; exit 2 ;;
  esac
done

[[ -n "$API_KEY" ]] || { echo "Error: --api-key <JELLYFIN_API_KEY> (or JELLYFIN_API_KEY env) is required."; exit 2; }
[[ "$EUID" == 0 ]] || { echo "Please run with sudo: sudo bash jellyfin/install-ubuntu.sh ..."; exit 1; }

REPO_ROOT="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL_DIR="/opt/channelbox-jellyfin"
DATA_DIR="/var/lib/channelbox-jellyfin"
ENV_DIR="/etc/channelbox-jellyfin"
ENV_FILE="$ENV_DIR/env"

NODE_BIN=""
for cand in "$(command -v node || true)" /opt/channelbox-node/bin/node /usr/local/bin/node /usr/bin/node; do
  if [[ -n "$cand" && -x "$cand" ]] && "$cand" -e 'process.exit(Number(process.versions.node.split(".")[0])>=22?0:1)'; then
    NODE_BIN="$cand"
    break
  fi
done
if [[ -z "$NODE_BIN" ]]; then
  echo "Error: Node.js 22+ is required. Install Node 22 LTS (e.g. via NodeSource) and re-run."
  exit 1
fi

FFMPEG_BIN=""
if [[ -x /usr/lib/jellyfin-ffmpeg/ffmpeg ]]; then
  FFMPEG_BIN="/usr/lib/jellyfin-ffmpeg/ffmpeg"
elif command -v ffmpeg >/dev/null; then
  FFMPEG_BIN="$(command -v ffmpeg)"
else
  echo "Error: ffmpeg not found (expected /usr/lib/jellyfin-ffmpeg/ffmpeg or ffmpeg in PATH)."
  exit 1
fi

echo "Using Node: $NODE_BIN ($("$NODE_BIN" -v))"
echo "Using ffmpeg: $FFMPEG_BIN"
if [[ -e /dev/dri/renderD128 ]]; then
  echo "Detected Intel/DRM render node: /dev/dri/renderD128"
fi

"$NODE_BIN" --check "$REPO_ROOT/jellyfin/bridge.mjs"

install -d -m 0755 "$INSTALL_DIR/app/src" "$INSTALL_DIR/jellyfin" "$DATA_DIR"
install -d -m 0700 "$ENV_DIR"
cp -a "$REPO_ROOT/app/package.json" "$INSTALL_DIR/app/package.json"
cp -a "$REPO_ROOT/app/src/." "$INSTALL_DIR/app/src/"
cp -a "$REPO_ROOT/jellyfin/." "$INSTALL_DIR/jellyfin/"
chmod 0755 "$INSTALL_DIR/jellyfin/bridge.mjs" "$INSTALL_DIR/jellyfin/install-ubuntu.sh"

umask 077
cat > "$ENV_FILE" <<EOF
JELLYFIN_URL=$JELLYFIN_URL
JELLYFIN_API_KEY=$API_KEY
BRIDGE_HOST=0.0.0.0
BRIDGE_PORT=$BRIDGE_PORT
BRIDGE_PUBLIC_URL=http://127.0.0.1:$BRIDGE_PORT
CHANNELBOX_JELLYFIN_DATA=$DATA_DIR
CHANNELBOX_HWACCEL=$HWACCEL
CHANNELBOX_BITRATE=$BITRATE
CHANNELBOX_FFMPEG=$FFMPEG_BIN
EOF
chmod 0600 "$ENV_FILE"

SUPP_GROUPS=()
for grp in render video; do
  if getent group "$grp" >/dev/null; then SUPP_GROUPS+=("$grp"); fi
done
SUPP_LINE=""
if (( ${#SUPP_GROUPS[@]} > 0 )); then
  SUPP_LINE="SupplementaryGroups=${SUPP_GROUPS[*]}"
fi

cat > /etc/systemd/system/channelbox-jellyfin.service <<EOF
[Unit]
Description=ChannelBox Live TV tuner & XMLTV bridge for Jellyfin
After=network-online.target jellyfin.service
Wants=network-online.target

[Service]
Type=simple
EnvironmentFile=$ENV_FILE
WorkingDirectory=$DATA_DIR
$SUPP_LINE
ExecStart=$NODE_BIN $INSTALL_DIR/jellyfin/bridge.mjs
Restart=always
RestartSec=3
KillMode=control-group
TimeoutStopSec=10

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now channelbox-jellyfin.service
systemctl restart channelbox-jellyfin.service

echo "Waiting for bridge health endpoint..."
for _ in $(seq 1 30); do
  if curl -fsS "http://127.0.0.1:$BRIDGE_PORT/health" >/dev/null 2>&1; then
    break
  fi
  sleep 1
done
curl -fsS "http://127.0.0.1:$BRIDGE_PORT/health"
echo

if [[ "$NO_REGISTER" == false ]]; then
  echo "Registering ChannelBox M3U tuner and XMLTV guide with Jellyfin..."
  set -a
  # shellcheck disable=SC1090
  source "$ENV_FILE"
  set +a
  "$NODE_BIN" "$INSTALL_DIR/jellyfin/bridge.mjs" --register
fi

echo "Done! ChannelBox Live TV bridge is running on port $BRIDGE_PORT."
