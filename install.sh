#!/usr/bin/env bash
# ChannelBox one-command installer for Raspberry Pi OS Lite 64-bit.
#
#   curl -fsSL https://raw.githubusercontent.com/pluerick/channelbox/main/install.sh | bash
#
# Add "-s -- --reboot" after bash to reboot automatically when finished.
# Re-run the same command at any time to update to the latest version.
# Overrides: CHANNELBOX_REPO=owner/repo  CHANNELBOX_REF=branch|tag|commit
set -euo pipefail

main() {
  local repo="${CHANNELBOX_REPO:-pluerick/channelbox}"
  local ref="${CHANNELBOX_REF:-main}"
  local reboot=false arg
  for arg in "$@"; do
    case "$arg" in
      --reboot) reboot=true ;;
      *) echo "Unknown option: $arg" >&2; exit 2 ;;
    esac
  done

  [[ "$(id -u)" != 0 ]] || { echo 'Run as your normal Pi user (not root or sudo); the installer uses sudo itself.' >&2; exit 1; }
  [[ "$(uname -m)" == aarch64 ]] || { echo 'ChannelBox needs Raspberry Pi OS Lite 64-bit (aarch64).' >&2; exit 1; }
  command -v curl >/dev/null || { sudo apt-get update && sudo apt-get install -y curl ca-certificates; }

  local dest="$HOME/channelbox-standalone"
  local staging="$dest.new"
  rm -rf -- "$staging"
  mkdir -p -- "$staging"
  echo "Downloading ChannelBox ($repo @ $ref)..."
  curl -fsSL "https://github.com/$repo/archive/$ref.tar.gz" | tar -xz --strip-components=1 -C "$staging"
  [[ -s "$staging/pi/install-standalone.sh" ]] || { echo 'Download did not contain pi/install-standalone.sh.' >&2; exit 1; }
  rm -rf -- "$dest.old"
  [[ ! -d "$dest" ]] || mv -- "$dest" "$dest.old"
  mv -- "$staging" "$dest"
  rm -rf -- "$dest.old"

  echo 'Running ChannelBox installer...'
  # Give the installer the real terminal (for sudo prompts) instead of this piped script.
  if { true </dev/tty; } 2>/dev/null; then
    bash "$dest/pi/install-standalone.sh" </dev/tty
  else
    bash "$dest/pi/install-standalone.sh" </dev/null
  fi

  if $reboot; then
    echo 'Rebooting so the HDMI/IR boot settings take effect...'
    sudo reboot
  else
    echo
    echo 'First install? Reboot once so the HDMI/IR boot settings take effect:  sudo reboot'
  fi
}

main "$@"
