"""Berkas media: simpan, perkecil, dan beri nama aman.

Modul ini dipakai backend (thread latar belakang) maupun UI (thread utama),
jadi tidak boleh menyentuh widget GTK. GdkPixbuf aman dipakai dari thread
mana pun untuk mengubah ukuran gambar.
"""

from __future__ import annotations

import mimetypes
import re
import shutil
from pathlib import Path

from .config import data_dir

IMAGE_TYPES = {"image", "sticker"}
VIDEO_TYPES = {"video"}
AUDIO_TYPES = {"audio"}
PREVIEW_SIZE = 360
STICKER_PREVIEW_SIZE = 180


def safe_name(value: str) -> str:
    text = re.sub(r"[^A-Za-z0-9._-]+", "_", value or "").strip("._")
    return text[:80] or "media"


def media_root(account_id: str) -> Path:
    path = data_dir() / "media" / safe_name(account_id)
    path.mkdir(parents=True, exist_ok=True)
    return path


def guess_kind(mime: str = "", name: str = "") -> str:
    """Tebak jenis media dari MIME atau ekstensi berkas."""
    mime = (mime or "").lower()
    if mime.startswith("image/"):
        return "sticker" if mime in {"image/webp", "image/avif"} else "image"
    if mime.startswith("video/"):
        return "video"
    if mime.startswith("audio/"):
        return "audio"
    if mime.startswith("application/"):
        return "document"
    suffix = Path(name or "").suffix.lower()
    if suffix in {".jpg", ".jpeg", ".png", ".gif", ".bmp", ".heic"}:
        return "image"
    if suffix in {".webp", ".avif"}:
        return "sticker"
    if suffix in {".mp4", ".mkv", ".mov", ".webm", ".3gp"}:
        return "video"
    if suffix in {".mp3", ".ogg", ".opus", ".m4a", ".wav", ".aac", ".amr"}:
        return "audio"
    return "document"


def extension_for(mime: str, name: str, kind: str) -> str:
    suffix = Path(name or "").suffix
    if suffix and len(suffix) <= 8:
        return suffix
    guessed = mimetypes.guess_extension((mime or "").split(";")[0].strip()) or ""
    if guessed:
        return guessed
    return {
        "image": ".jpg",
        "sticker": ".webp",
        "video": ".mp4",
        "audio": ".ogg",
        "document": ".bin",
    }.get(kind, ".bin")


def human_size(size: int) -> str:
    if size <= 0:
        return ""
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.0f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def kind_label(kind: str, name: str = "") -> str:
    return {
        "image": "Foto",
        "sticker": "Stiker",
        "video": "Video",
        "audio": "Pesan suara",
        "document": Path(name).name if name else "Dokumen",
        "location": "Lokasi",
        "contact": "Kontak",
        "revoked": "Pesan dihapus",
    }.get(kind, name or "Media")


def make_thumb(source: str | Path, destination: str | Path, size: int = PREVIEW_SIZE) -> str:
    """Buat pratinjau kecil dari gambar. Mengembalikan path atau "" bila gagal."""
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        loader = GdkPixbuf.PixbufLoader()
        loader.write(Path(source).read_bytes())
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return ""
        width, height = pixbuf.get_width(), pixbuf.get_height()
        if width <= 0 or height <= 0:
            return ""
        scale = min(1.0, size / max(width, height))
        if scale < 1.0:
            scaled = pixbuf.scale_simple(
                max(1, round(width * scale)),
                max(1, round(height * scale)),
                GdkPixbuf.InterpType.BILINEAR,
            )
            if scaled is not None:
                pixbuf = scaled
        destination = Path(destination)
        fmt = "png" if destination.suffix.lower() == ".png" else "jpeg"
        if fmt == "jpeg" and pixbuf.get_has_alpha():
            # JPEG tidak mendukung transparansi; latar putih agar tidak hitam.
            background = GdkPixbuf.Pixbuf.new(
                GdkPixbuf.Colorspace.RGB, False, 8, pixbuf.get_width(), pixbuf.get_height()
            )
            background.fill(0xFFFFFFFF)
            pixbuf.composite(
                background,
                0,
                0,
                pixbuf.get_width(),
                pixbuf.get_height(),
                0,
                0,
                1,
                1,
                GdkPixbuf.InterpType.NEAREST,
                255,
            )
            pixbuf = background
        ok, buffer = pixbuf.save_to_bufferv(fmt, [], [])
        if not ok or not buffer:
            return ""
        destination.write_bytes(bytes(buffer))
        return str(destination)
    except Exception:  # noqa: BLE001 - pratinjau opsional
        return ""


def save_incoming(
    account_id: str,
    msg_id: str,
    data: bytes,
    *,
    mime: str = "",
    name: str = "",
    kind: str = "",
    thumb: bytes = b"",
) -> tuple[str, str]:
    """Simpan media masuk; mengembalikan (path asli, path pratinjau)."""
    kind = kind or guess_kind(mime, name)
    root = media_root(account_id)
    stem = safe_name(f"{msg_id}-{Path(name or '').stem or kind}")
    path = root / f"{stem}{extension_for(mime, name, kind)}"
    path.write_bytes(data)

    preview = ""
    if kind in IMAGE_TYPES:
        preview = make_thumb(
            path,
            root / f"{stem}-thumb.jpg",
            STICKER_PREVIEW_SIZE if kind == "sticker" else PREVIEW_SIZE,
        )
    if not preview and thumb:
        thumb_path = root / f"{stem}-thumb.jpg"
        thumb_path.write_bytes(thumb)
        preview = str(thumb_path)
    return str(path), preview


def save_outgoing(
    account_id: str,
    msg_id: str,
    source: str | Path,
    *,
    kind: str = "",
    mime: str = "",
    name: str = "",
) -> tuple[str, str]:
    """Salin berkas yang akan dikirim ke folder media milik aplikasi."""
    source = Path(source)
    kind = kind or guess_kind(mime or mimetypes.guess_type(source.name)[0] or "", name or source.name)
    root = media_root(account_id)
    stem = safe_name(f"{msg_id}-{Path(name or source.name).stem or kind}")
    path = root / f"{stem}{source.suffix or extension_for(mime, name or source.name, kind)}"
    if source.resolve() != path.resolve():
        shutil.copyfile(source, path)

    preview = ""
    if kind in IMAGE_TYPES:
        preview = make_thumb(
            path,
            root / f"{stem}-thumb.jpg",
            STICKER_PREVIEW_SIZE if kind == "sticker" else PREVIEW_SIZE,
        )
    return str(path), preview


def save_clipboard_image(data: bytes) -> Path:
    """Simpan gambar dari clipboard ke berkas sementara agar bisa dikirim."""
    target = media_root("_temp") / f"paste-{safe_name(str(__import__('time').time_ns()))}.png"
    target.write_bytes(data)
    return target
