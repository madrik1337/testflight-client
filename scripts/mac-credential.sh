#!/usr/bin/env bash
# Create data/credential.bin on an Apple silicon Mac. Needs Docker and an iPhone/iPad app
# from the Mac App Store, installed with the same Apple ID and opened once.
# Usage: scripts/mac-credential.sh "/Applications/Some App.app"
set -euo pipefail
cd "$(dirname "$0")/.."
[ $# = 1 ] || { sed -n '2,4p' "$0" >&2; exit 1; }
docker build --target mac-tool --output mac-tool .
models=$(mktemp -d)
trap 'rm -rf "$models"' EXIT
sudo env UNFAIRPLAY_MODEL_DIR="$models" SUDO_UID="$(id -u)" SUDO_GID="$(id -g)" \
    ./mac-tool/unfairplay setup --app "$1"
mkdir -p data
model=$(find "$models" -type f -size +3k | head -1)
[ -n "$model" ] || { echo "no model was created" >&2; exit 1; }
install -m 600 "$model" data/credential.bin
echo "Saved data/credential.bin"
