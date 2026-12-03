#!/usr/bin/env bash
# Bangun paket distribusi Wachat: .deb dan AppImage.
#
#   ./packaging/build.sh            # keduanya
#   ./packaging/build.sh deb        # hanya .deb
#   ./packaging/build.sh appimage   # hanya AppImage
#
# Hasil ada di dist/. Dependensi Python (neonize & kawan-kawan) diunduh ke
# build/vendor, jadi langkah ini butuh koneksi internet.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

APP_ID="id.wachat.Wachat"
ARCH="amd64"
VERSION="$(sed -n 's/^APP_VERSION = "\(.*\)"$/\1/p' wachat/config.py)"
if [ -z "$VERSION" ]; then
    echo "Gagal membaca APP_VERSION dari wachat/config.py" >&2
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
echo "==> Mengumpulkan dependensi Python ke build/vendor"
if [ -d "$VENDOR" ] && [ -n "$(ls -A "$VENDOR" 2>/dev/null)" ]; then
    echo "    (memakai build/vendor yang sudah ada; hapus folder itu untuk menyegarkan)"
else
    python3 -m pip install --quiet --disable-pip-version-check \
        --target "$VENDOR" --upgrade \
        "neonize==0.12.4" "qrcode[pil]"
fi
# Buang bagian yang tidak diperlukan saat runtime agar paket tidak membengkak.
find "$VENDOR" -type d -name "__pycache__" -prune -exec rm -rf {} +
find "$VENDOR" -type d -name "tests" -prune -exec rm -rf {} +
rm -rf "$VENDOR"/bin "$VENDOR"/pytest "$VENDOR"/pytest-* "$VENDOR"/_pytest 2>/dev/null || true

copy_payload() {
    # $1 = direktori tujuan; menghasilkan <tujuan>/{wachat,vendor,launch.py}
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
    echo "==> Menyiapkan .deb"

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
Description: Klien WhatsApp multi-akun dengan satu daftar percakapan
 Wachat menggabungkan beberapa nomor WhatsApp dalam satu daftar obrolan
 dengan penanda warna per akun. Balasan otomatis dikirim lewat akun
 pemilik percakapan sehingga tidak ada risiko salah nomor.
 .
 Fitur: status kontak aktif real-time, pesan cepat, balasan otomatis,
 lima tema antarmuka, dan semua data disimpan lokal di perangkat.
 .
 Ini adalah klien tidak resmi dan tidak berafiliasi dengan WhatsApp.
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
    echo "==> Menyiapkan AppImage"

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
        echo "==> Mengunduh AppImage runtime"
        curl -fsSL --retry 3 --max-time 120 -o "$runtime" \
            "https://github.com/AppImage/type2-runtime/releases/download/continuous/runtime-x86_64" \
            || { echo "Gagal mengunduh runtime AppImage" >&2; return 1; }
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
        build_appimage || echo "Lewati AppImage (lihat pesan di atas)." >&2
        ;;
    *)
        echo "Pemakaian: $0 [all|deb|appimage]" >&2
        exit 2
        ;;
esac

echo
echo "==> Selesai. Hasil di dist/:"
rm -f "$DIST/SHA256SUMS"
( cd "$DIST" && sha256sum ./*.deb ./*.AppImage > SHA256SUMS 2>/dev/null ) || true
ls -lh "$DIST"