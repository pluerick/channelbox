#!/usr/bin/env bash
# Shrink a raw Raspberry Pi SD card .img file to minimum ext4 size (+256 MiB margin)
# so it fits on any 8 GB / 16 GB / 32 GB+ card regardless of exact sector count.
# Cloned ChannelBox images automatically expand back to full card size on first boot.
set -euo pipefail

if [[ "${1:-}" == "-h" || "${1:-}" == "--help" || $# -lt 1 || $# -gt 2 ]]; then
  echo "Usage: sudo bash pi/shrink-image.sh <source.img> [output.img]"
  exit 2
fi

[[ "$EUID" == 0 ]] || { echo "Run with sudo: sudo bash pi/shrink-image.sh <source.img> [output.img]" >&2; exit 1; }

for tool in losetup sfdisk e2fsck resize2fs dumpe2fs truncate python3; do
  command -v "$tool" >/dev/null 2>&1 || { echo "Missing required tool: $tool" >&2; exit 1; }
done

SRC="$1"
[[ -f "$SRC" ]] || { echo "Source image not found: $SRC" >&2; exit 1; }

if [[ $# -eq 2 ]]; then
  TARGET="$2"
  echo "Copying $SRC -> $TARGET ..."
  cp --sparse=auto "$SRC" "$TARGET"
else
  TARGET="$SRC"
fi

ORIG_BYTES=$(stat -c %s "$TARGET")
echo "Inspecting partition table of $TARGET ($((ORIG_BYTES / 1024 / 1024)) MiB)..."

PART_INFO=$(sfdisk --json "$TARGET" | python3 -c '
import json, sys
data = json.load(sys.stdin)
parts = data.get("partitiontable", {}).get("partitions", [])
if len(parts) < 2:
    raise SystemExit("Expected at least 2 partitions (boot + root).")
p2 = parts[1]
print(p2["start"], p2["size"])
')
read -r START_SEC SIZE_SEC <<< "$PART_INFO"

LOOP_DEV=""
cleanup() {
  if [[ -n "$LOOP_DEV" ]]; then
    losetup -d "$LOOP_DEV" 2>/dev/null || true
    LOOP_DEV=""
  fi
}
trap cleanup EXIT

LOOP_DEV=$(losetup --find --show --offset $((START_SEC * 512)) --sizelimit $((SIZE_SEC * 512)) "$TARGET")

echo "Checking ext4 filesystem on $LOOP_DEV ..."
set +e
e2fsck -p -f "$LOOP_DEV"
FSCK_RC=$?
set -e
if (( FSCK_RC > 1 )); then
  e2fsck -f -y "$LOOP_DEV"
fi

BLOCK_SIZE=$(dumpe2fs -h "$LOOP_DEV" 2>/dev/null | awk -F: '/^Block size:/ {gsub(/[[:space:]]/, "", $2); print $2}')
CUR_BLOCKS=$(dumpe2fs -h "$LOOP_DEV" 2>/dev/null | awk -F: '/^Block count:/ {gsub(/[[:space:]]/, "", $2); print $2}')
MIN_BLOCKS=$(resize2fs -P "$LOOP_DEV" 2>/dev/null | awk -F: '{gsub(/[[:space:]]/, "", $2); print $2}')

if [[ -z "$BLOCK_SIZE" || -z "$CUR_BLOCKS" || -z "$MIN_BLOCKS" ]]; then
  echo "Could not determine ext4 block geometry." >&2
  exit 1
fi

# Add 256 MiB headroom and align up to a 4 MiB boundary.
EXTRA_BYTES=$((256 * 1024 * 1024))
EXTRA_BLOCKS=$((EXTRA_BYTES / BLOCK_SIZE))
ALIGN_BLOCKS=$(( (4 * 1024 * 1024) / BLOCK_SIZE ))
TARGET_BLOCKS=$((MIN_BLOCKS + EXTRA_BLOCKS))
TARGET_BLOCKS=$(( ((TARGET_BLOCKS + ALIGN_BLOCKS - 1) / ALIGN_BLOCKS) * ALIGN_BLOCKS ))

echo "ext4 blocks: current=$CUR_BLOCKS min=$MIN_BLOCKS target=$TARGET_BLOCKS (block_size=$BLOCK_SIZE)"

if (( TARGET_BLOCKS < CUR_BLOCKS )); then
  echo "Shrinking ext4 filesystem to $TARGET_BLOCKS blocks..."
  resize2fs "$LOOP_DEV" "$TARGET_BLOCKS"
  set +e
  e2fsck -p -f "$LOOP_DEV"
  FSCK_RC=$?
  set -e
  if (( FSCK_RC > 1 )); then
    e2fsck -f -y "$LOOP_DEV"
  fi
  cleanup

  NEW_FS_BYTES=$((TARGET_BLOCKS * BLOCK_SIZE))
  # Add 4 MiB partition padding beyond the end of the ext4 filesystem.
  NEW_PART_SECTORS=$(( (NEW_FS_BYTES + 4 * 1024 * 1024 + 511) / 512 ))
  echo "Updating partition 2 to start=$START_SEC size=$NEW_PART_SECTORS sectors (preserving PARTUUID)..."
  printf '%s,%s\n' "$START_SEC" "$NEW_PART_SECTORS" | sfdisk --no-reread --force -N 2 "$TARGET" >/dev/null

  FINAL_BYTES=$(( (START_SEC + NEW_PART_SECTORS + 2048) * 512 ))
  echo "Truncating $TARGET to $((FINAL_BYTES / 1024 / 1024)) MiB..."
  truncate -s "$FINAL_BYTES" "$TARGET"
else
  cleanup
  FINAL_BYTES="$ORIG_BYTES"
  echo "Image is already near minimum size; no shrink needed."
fi

echo "Done! $((ORIG_BYTES / 1024 / 1024)) MiB -> $((FINAL_BYTES / 1024 / 1024)) MiB"
echo "Flash $TARGET onto any 8 GB / 16 GB / 32 GB+ microSD card; first boot auto-expands to full card size."
