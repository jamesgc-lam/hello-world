#!/usr/bin/env bash
# Fetch mkgmap + splitter jars and verify system dependencies.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
VENDOR="$REPO_ROOT/vendor"
mkdir -p "$VENDOR"

MKGMAP_URL="${MKGMAP_URL:-https://www.mkgmap.org.uk/download/mkgmap-r4923.tar.gz}"
SPLITTER_URL="${SPLITTER_URL:-https://www.mkgmap.org.uk/download/splitter-r653.tar.gz}"

fetch_jar() {
  local name="$1" url="$2"
  if [[ -f "$VENDOR/$name.jar" ]]; then
    echo "✓ $name.jar already present"
    return
  fi
  local tmpdir
  tmpdir="$(mktemp -d)"
  trap 'rm -rf "$tmpdir"' RETURN
  echo "↓ Downloading $name from $url"
  curl -fsSL "$url" -o "$tmpdir/$name.tgz"
  tar -C "$tmpdir" -xzf "$tmpdir/$name.tgz"
  local found
  found="$(find "$tmpdir" -maxdepth 3 -name "$name.jar" | head -n1)"
  if [[ -z "$found" ]]; then
    echo "✗ Could not find $name.jar inside archive" >&2
    exit 1
  fi
  cp "$found" "$VENDOR/$name.jar"
  echo "✓ Installed $VENDOR/$name.jar"
}

check() {
  local name="$1"
  if ! command -v "$name" >/dev/null 2>&1; then
    echo "✗ Missing dependency: $name" >&2
    return 1
  fi
  echo "✓ $name: $(command -v "$name")"
}

echo "Checking system dependencies..."
check java || { echo "Install a JRE >= 11 (e.g. apt install default-jre)"; exit 1; }
check ogr2ogr || { echo "Install GDAL (e.g. apt install gdal-bin)"; exit 1; }
check gdal_contour || { echo "Install GDAL (e.g. apt install gdal-bin)"; exit 1; }

fetch_jar mkgmap "$MKGMAP_URL"
fetch_jar splitter "$SPLITTER_URL"

echo ""
echo "All set. Now install the Python package:"
echo "    pip install -e ."
