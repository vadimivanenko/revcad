#!/usr/bin/env bash
# Build RevCAD release artifacts into dist/.
# Usage: ./scripts/make_release.sh [VERSION]   (default: 0.1.0)
set -euo pipefail

VERSION="${1:-0.1.0}"
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
DIST="$ROOT/dist"
APP_DIR="$ROOT/app"
APP_NAME="RevCAD"

echo "== RevCAD release ${VERSION} -> ${DIST}"
rm -rf "$DIST"
mkdir -p "$DIST"

# 1) App: Release build via XcodeGen + xcodebuild
cd "$APP_DIR"
xcodegen generate >/dev/null
xcodebuild -project RevCAD.xcodeproj -scheme RevCAD -configuration Release \
  -derivedDataPath build-release build >/dev/null
APP_PATH="$APP_DIR/build-release/Build/Products/Release/${APP_NAME}.app"
if [ ! -d "$APP_PATH" ]; then
  echo "app was not built: $APP_PATH" >&2
  exit 1
fi

# 2) zip
/usr/bin/ditto -c -k --keepParent "$APP_PATH" "$DIST/${APP_NAME}-${VERSION}-macOS.zip"

# 3) dmg (app + Applications symlink for drag-and-drop install)
STAGE="$(mktemp -d)"
cp -R "$APP_PATH" "$STAGE/"
ln -s /Applications "$STAGE/Applications"
hdiutil create -quiet -volname "$APP_NAME" -srcfolder "$STAGE" -ov -format UDZO \
  "$DIST/${APP_NAME}-${VERSION}-macOS.dmg"
rm -rf "$STAGE"

# 4) engine tarball (extracts to ~/revcad/engine)
STAGE_E="$(mktemp -d)"
mkdir -p "$STAGE_E/engine"
rsync -a \
  --exclude '__pycache__' --exclude '.pytest_cache' --exclude '*.pyc' \
  "$ROOT/engine/revcad_engine" "$ROOT/engine/scripts" "$ROOT/engine/tests" \
  "$ROOT/engine/pyproject.toml" \
  "$STAGE_E/engine/"
tar -czf "$DIST/revcad-engine-${VERSION}.tar.gz" -C "$STAGE_E" engine
rm -rf "$STAGE_E"

# 5) checksums
cd "$DIST"
shasum -a 256 ./* > SHA256SUMS.txt
echo "== artifacts:"
ls -lh "$DIST"
echo "== checksums:"
cat "$DIST/SHA256SUMS.txt"
