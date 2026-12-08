#!/bin/sh
# Usage: scripts/cached_download.sh URL FILE
#
# Download URL to FILE, unless FILE is already there. FILE should be under
# downloads/, which `make ai-setup` links to a cache shared by every worktree.
#
# - A stalled transfer (under 1 KB/s for 60 seconds) fails and is retried.
# - The download is written under another name and renamed when complete, so
#   FILE is never a partial download, even when two builds share the cache.
# - A file already there is touched, to mark it as used for `make ai-teardown`.
set -eu

url=$1
dest=$2

if [ -s "$dest" ]; then
  touch "$dest"
  exit 0
fi

mkdir -p "$(dirname "$dest")"
part="$dest.$$.part"
trap 'rm -f "$part"' EXIT

curl --fail --location --retry 3 --retry-all-errors --connect-timeout 30 \
  --speed-limit 1024 --speed-time 60 "$url" -o "$part"
mv "$part" "$dest"
