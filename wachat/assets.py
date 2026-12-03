"""Pasang ikon aplikasi dan entri desktop ke folder pengguna.

GTK mencari ikon lewat nama tema, dan panel tray (StatusNotifierItem) juga
memakai nama ikon. Karena itu berkas SVG disalin ke direktori ikon pengguna
dengan nama sesuai APP_ID, bukan sekadar dibaca dari folder proyek.
"""

from __future__ import annotations

import os
import shlex
from pathlib import Path

from .config import APP_ID, APP_NAME

ASSETS = Path(__file__).resolve().parent / "assets"
ICON_NAME = APP_ID
NOTIF_ICON_NAME = f"{APP_ID}-notif"
# Panel tray (GTK3/librsvg) crash saat merender SVG berisi PNG tersemat,
# jadi ikon dipasang sebagai PNG di banyak ukuran. Sumbernya tetap SVG.
ICON_SIZES = (16, 22, 24, 32, 48, 64, 128, 256)


def _data_home() -> Path:
    return Path(os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share"))


def icon_path(notif: bool = False, size: int = 256) -> Path:
    name = NOTIF_ICON_NAME if notif else ICON_NAME
    return (
        _data_home()
        / "icons"
        / "hicolor"
        / f"{size}x{size}"
        / "apps"
        / f"{name}.png"
    )


def _render_icon(source: Path, target: Path, size: int) -> None:
    import gi

    gi.require_version("GdkPixbuf", "2.0")
    from gi.repository import GdkPixbuf

    pixbuf = GdkPixbuf.Pixbuf.new_from_file_at_scale(
        str(source), size, size, True
    )
    pixbuf.savev(str(target), "png", [], [])


def _ensure_hicolor_index(hicolor: Path) -> None:
    """Pastikan hicolor pengguna punya index.theme.

    Banyak sistem punya ``~/.local/share/icons/hicolor`` tanpa
    ``index.theme``; tanpa berkas itu GTK mengabaikan seluruh tema sehingga
    ikon aplikasi (termasuk ikon tray) tidak ditemukan.
    """
    index = hicolor / "index.theme"
    if index.exists():
        return
    system = Path("/usr/share/icons/hicolor/index.theme")
    try:
        if system.exists():
            index.write_bytes(system.read_bytes())
        else:
            index.write_text(
                "[Icon Theme]\n"
                "Name=Hicolor\n"
                "Comment=Fallback icon theme\n"
                "Hidden=true\n"
                "Directories=scalable/apps\n\n"
                "[scalable/apps]\n"
                "Size=64\n"
                "Type=Scalable\n"
                "Context=Applications\n",
                encoding="utf-8",
            )
    except OSError:
        pass


def install_assets() -> None:
    """Salin ikon + .desktop. Aman dipanggil setiap kali aplikasi dibuka."""
    hicolor = _data_home() / "icons" / "hicolor"
    _ensure_hicolor_index(hicolor)
    pairs = (
        ("wachat.svg", ICON_NAME),
        ("wachat_notif.svg", NOTIF_ICON_NAME),
    )
    for source_name, target_name in pairs:
        source = ASSETS / source_name
        if not source.exists():
            continue
        try:
            source_mtime = source.stat().st_mtime
        except OSError:
            continue
        # SVG lama (versi sebelumnya) bisa membuat panel tray GTK3 crash.
        stale = hicolor / "scalable" / "apps" / f"{target_name}.svg"
        try:
            if stale.exists():
                stale.unlink()
        except OSError:
            pass
        for size in ICON_SIZES:
            apps = hicolor / f"{size}x{size}" / "apps"
            apps.mkdir(parents=True, exist_ok=True)
            target = apps / f"{target_name}.png"
            try:
                if target.exists() and target.stat().st_mtime >= source_mtime:
                    continue
                _render_icon(source, target, size)
            except Exception:  # noqa: BLE001 - ikon opsional
                pass

    launcher = Path(__file__).resolve().parent.parent / "run.sh"
    # Mode AppImage: arahkan ke berkas AppImage agar entri desktop tetap jalan.
    appimage = os.environ.get("APPIMAGE", "").strip()
    if appimage and Path(appimage).exists():
        command = shlex.quote(appimage)
    elif launcher.exists():
        command = shlex.quote(str(launcher))
    else:
        # Dipasang lewat paket: perintah tersedia di PATH.
        command = "wachat"
    desktop = _data_home() / "applications" / f"{APP_ID}.desktop"
    desktop.parent.mkdir(parents=True, exist_ok=True)
    entry = (
        "[Desktop Entry]\n"
        f"Name={APP_NAME}\n"
        "Comment=Klien WhatsApp multi-akun\n"
        f"Exec={command}\n"
        f"Icon={ICON_NAME}\n"
        "Terminal=false\n"
        "Type=Application\n"
        "Categories=Network;InstantMessaging;\n"
        f"StartupWMClass={APP_ID}\n"
    )
    try:
        if not desktop.exists() or desktop.read_text(encoding="utf-8") != entry:
            desktop.write_text(entry, encoding="utf-8")
    except OSError:
        pass
