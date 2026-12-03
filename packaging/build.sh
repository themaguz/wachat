#!/usr/bin/env bash
# Build the Wachat distribution packages: .deb and AppImage.
#
#   ./packaging/build.sh            # both
#   ./packaging/build.sh deb        # .deb only
#   ./packaging/build.sh appimage   # AppImage only
#
# Output goes to dist/. Python dependencies (neonize and friends) are
# downloaded into build/vendor, so this step needs internet access.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

APP_ID="id.wachat.Wachat"
ARCH="amd64"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' wachat/config.py)"
if [ -z "$VERSION" ]; then
    echo "Failed to read APP_VERSION from wachat/config.py" >&2
    exit 1
fi

TARGET="${1:-all}"
BUILD="$ROOT/build"
DIST="$ROOT/dist"
VENDOR="$BUILD/vendor"
HOMEPAGE="${WACHAT_HOMEPAGE:-https://github.com/themaguz/wachat}"

echo "==> Wachat $VERSION ($TARGET)"

rm -rf "$BUILD/deb" "$BUILD/Wachat.AppDir" "$BUILD/appdir.squashfs"
mkdir -p "$BUILD" "$DIST"

# --------------------------------------------------------------- dependensi
echo "==> Collecting Python dependencies into build/vendor"
if [ -d "$VENDOR" ] && [ -n "$(ls -A "$VENDOR" 2>/dev/null)" ]; then
    echo "    (reusing existing build/vendor; delete that folder to refresh)"
else
    python3 -m pip install --quiet --disable-pip-version-check \
        --target "$VENDOR" --upgrade \
        "neonize==0.12.4" "qrcode[pil]"
fi
# Remove parts not needed at runtime so the package stays small.
find "$VENDOR" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "$VENDOR" -type d -name "tests" -prune -exec rm -rf {} +
rm -rf "$VENDOR"/bin "$VENDOR"/pytest "$VENDOR"/pytest-* "$VENDOR"/_pytest 2>/dev/null || true

copy_payload() {
    # $1 = destination directory; produces <dest>/{wachat,vendor,launch.py}
    local dest="$1"
    mkdir -p "$dest"
    cp -a wachat "$dest/wachat"
    find "$dest/wachat" -type d -name "__pycache__" -prune -exec rm -rf {} +
    cp -a "$VENDOR" "$dest/vendor"
    cp packaging/launch.py "$dest/launch.py"
}

# ------------------------------------------------------------------- .deb
build_deb() {
    local stage="$BUILD/deb"
    echo "==> Preparing .deb"

    mkdir -p "$stage/DEBIAN" \
        "$stage/usr/bin" "$stage/usr/lib/wachat" \
        "$stage/usr/share/applications" \
        "$stage/usr/share/icons/hicolor/scalable/apps" \
        "$stage/usr/share/metainfo" \
        "$stage/usr/share/doc/wachat"

    copy_payload "$stage/usr/lib/wachat"
    cp packaging/wachat.desktop "$stage/usr/share/applications/$APP_ID.desktop"
    cp packaging/id.wachat.Wachat.metainfo.xml "$stage/usr/share/metainfo/$APP_ID.metainfo.xml"
    cp wachat/assets/wachat.svg "$stage/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg"
    cp wachat/assets/wachat_notif.svg "$stage/usr/share/icons/hicolor/scalable/apps/$APP_ID-notif.svg"
    cp LICENSE "$stage/usr/share/doc/wachat/copyright"
    gzip -9cn packaging/changelog > "$stage/usr/share/doc/wachat/changelog.gz"

    cp packaging/deb-launcher.sh "$stage/usr/bin/wachat"
    chmod 0755 "$stage/usr/bin/wachat"

    local installed_size
    installed_size="$(du -sk "$stage/usr" | cut -f1)"

    cat > "$stage/DEBIAN/control" <<EOF
Package: wachat
Version: $VERSION
Section: net
Priority: optional
Architecture: $ARCH
Maintainer: Wachat contributors <wachat@users.noreply.github.com>
Installed-Size: $installed_size
Depends: python3 (>= 3.12), python3 (<< 3.13), python3-gi, gir1.2-gtk-4.0 (>= 4.12), gir1.2-adw-1 (>= 1.4), gir1.2-gdkpixbuf-2.0, gir1.2-glib-2.0, libmagic1, libglib2.0-0
Homepage: $HOMEPAGE
Description: Multi-account WhatsApp client with a single conversation list
 Wachat combines several WhatsApp numbers into a single conversation list
 with a color ring marking each account. Auto-replies are sent through the
 account that owns the conversation, so there is no risk of a wrong number.
 .
 Features: real-time contact presence, quick replies, auto-replies, five
 interface themes, and all data stored locally on the device.
 .
 This is an unofficial client and is not affiliated with WhatsApp.
EOF

    cp packaging/deb-postinst.sh "$stage/DEBIAN/postinst"
    cp packaging/deb-postrm.sh "$stage/DEBIAN/postrm"
    chmod 0755 "$stage/DEBIAN/postinst" "$stage/DEBIAN/postrm"
    find "$stage/DEBIAN" -type f -exec chmod 0644 {} +
    chmod 0755 "$stage/DEBIAN/postinst" "$stage/DEBIAN/postrm"
    chmod 0755 "$stage/DEBIAN"

    dpkg-deb --root-owner-group --build "$stage" "$DIST/wachat_${VERSION}_${ARCH}.deb"
}

# --------------------------------------------------------------- AppImage
build_appimage() {
    local appdir="$BUILD/Wachat.AppDir"
    local runtime="$BUILD/runtime-x86_64"
    local out="$DIST/Wachat-${VERSION}-x86_64.AppImage"
    echo "==> Preparing AppImage"

    mkdir -p "$appdir/usr/lib/wachat" \
        "$appdir/usr/share/applications" \
        "$appdir/usr/share/icons/hicolor/scalable/apps" \
        "$appdir/usr/share/metainfo"

    copy_payload "$appdir/usr/lib/wachat"
    cp packaging/AppRun "$appdir/AppRun"
    chmod 0755 "$appdir/AppRun"
    cp packaging/wachat.desktop "$appdir/$APP_ID.desktop"
    cp packaging/wachat.desktop "$appdir/usr/share/applications/$APP_ID.desktop"
    cp packaging/id.wachat.Wachat.metainfo.xml "$appdir/usr/share/metainfo/$APP_ID.metainfo.xml"
    cp wachat/assets/wachat.svg "$appdir/$APP_ID.svg"
    cp wachat/assets/wachat.svg "$appdir/usr/share/icons/hicolor/scalable/apps/$APP_ID.svg"
    cp wachat/assets/wachat_notif.svg "$appdir/usr/share/icons/hicolor/scalable/apps/$APP_ID-notif.svg"
    ln -sf "$APP_ID.svg" "$appdir/.DirIcon"

    if [ ! -s "$runtime" ]; then
        echo "==> Downloading AppImage runtime"
        curl -fsSL --retry 3 --max-time 120 -o "$runtime" \
            "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64" \
            || { echo "Failed to download AppImage runtime" >&2; return 1; }
    fi

    mksquashfs "$appdir" "$BUILD/appdir.squashfs" \
        -root-owned -noappend -no-progress -comp zstd -Xcompression-level 19 >/dev/null

    cat "$runtime" "$BUILD/appdir.squashfs" > "$out"
    chmod 0755 "$out"
}

case "$TARGET" in
    deb) build_deb ;;
    appimage) build_appimage ;;
    all)
        build_deb
        build_appimage || echo "Skipping AppImage (see message above)." >&2
        ;;
    *)
        echo "Usage: $0 [all|deb|appimage]" >&2
        exit 2
        ;;
esac

echo
echo "==> Done. Output in dist/:"
rm -f "$DIST/SHA256SUMS"
( cd "$DIST" && sha256sum ./*.deb ./*.AppImage > SHA256SUMS 2>/dev/null ) || true
ls -lh "$DIST"