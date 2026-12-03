"""Widget kecil yang dipakai bersama oleh daftar chat dan tampilan chat."""

from __future__ import annotations

import math

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, GLib, Gtk


def rgba_from_hex(value: str, fallback: str = "#3584e4") -> Gdk.RGBA:
    rgba = Gdk.RGBA()
    if not value or not rgba.parse(value):
        rgba.parse(fallback)
    return rgba


def _hex_color(rgba: Gdk.RGBA) -> str:
    return "#%02x%02x%02x" % (
        round(rgba.red * 255),
        round(rgba.green * 255),
        round(rgba.blue * 255),
    )


class ColorDot(Gtk.DrawingArea):
    """Titik berwarna sebagai penanda akun."""

    def __init__(self, color: str = "#3584e4", size: int = 10):
        super().__init__(content_width=size, content_height=size)
        self._rgba = rgba_from_hex(color)
        self.set_draw_func(self._draw)

    def set_color(self, color: str) -> None:
        self._rgba = rgba_from_hex(color)
        self.queue_draw()

    def _draw(self, area: Gtk.DrawingArea, cr, width: int, height: int) -> None:  # noqa: ANN001
        radius = min(width, height) / 2
        cr.set_source_rgba(
            self._rgba.red, self._rgba.green, self._rgba.blue, self._rgba.alpha
        )
        cr.arc(width / 2, height / 2, radius, 0, 2 * math.pi)
        cr.fill()


# Warna avatar berbeda per akun. GTK4 tidak punya CSS per-widget, jadi
# kelas warna dibuat dinamis dan didaftarkan sekali untuk seluruh display.
_AVATAR_RULES: dict[str, str] = {}
_AVATAR_PROVIDER = Gtk.CssProvider()
_AVATAR_PROVIDER_ADDED = False


def _avatar_color_class(color: str) -> str:
    rgba = rgba_from_hex(color)
    hex_color = _hex_color(rgba)
    name = f"wa-avatar-{hex_color[1:]}"
    if name not in _AVATAR_RULES:
        # Teks putih kurang terbaca di warna terang (mis. kuning).
        luminance = 0.2126 * rgba.red + 0.7152 * rgba.green + 0.0722 * rgba.blue
        foreground = "#000000" if luminance > 0.62 else "#ffffff"
        _AVATAR_RULES[name] = (
            f".{name} {{ background-color: {hex_color}; color: {foreground}; }}"
        )
        _AVATAR_PROVIDER.load_from_data(
            "\n".join(_AVATAR_RULES.values()).encode("utf-8")
        )
        global _AVATAR_PROVIDER_ADDED
        if not _AVATAR_PROVIDER_ADDED:
            display = Gdk.Display.get_default()
            if display is not None:
                Gtk.StyleContext.add_provider_for_display(
                    display,
                    _AVATAR_PROVIDER,
                    Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION + 1,
                )
                _AVATAR_PROVIDER_ADDED = True
    return name


def initials_for(name: str) -> str:
    """Inisial pendek: 'Klien Firdaus' -> 'KF', nomor -> dua digit terakhir."""
    name = (name or "").strip()
    if not name:
        return "?"
    if name.isdigit():
        return name[-2:]
    parts = [part for part in name.split() if part]
    if len(parts) >= 2:
        return (parts[0][0] + parts[1][0]).upper()
    return name[:2].upper()


class AvatarBadge(Gtk.Overlay):
    """Foto profil WhatsApp, atau lingkaran berwarna dengan inisial.

    Foto asli ditampilkan lewat Adw.Avatar (memotong bulat). Bila chat tidak
    punya foto, dipakai inisial di atas warna akun karena Adw.Avatar memakai
    warna pastel yang inisialnya nyaris tak terbaca di tema terang.

    Avatar dikelilingi cincin (ring) berwarna sesuai warna profil akun.
    Cincin inilah yang membedakan percakapan milik akun berbeda saat beberapa
    akun aktif -- tanpa lencana nomor yang menutupi sudut foto profil.
    """

    def __init__(self, size: int = 40):
        super().__init__()
        self._size = size
        self._ring_width = 3
        inner = max(12, size - 2 * self._ring_width)
        self._inner_size = inner
        self._color_class = ""
        self._name = ""
        self._picture: bytes | None = None

        # Overlay berukuran tepat sebesar avatar dan dipusatkan vertikal di
        # dalam baris, agar foto tidak melar mengikuti tinggi baris.
        self.set_halign(Gtk.Align.START)
        self.set_valign(Gtk.Align.CENTER)
        self.set_size_request(size, size)

        # Cincin berwarna akun: padding CSS (3px) menjadi tebal border,
        # sedangkan latar kotak diisi warna profil akun lewat kelas dinamis.
        self._ring = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        self._ring.add_css_class("wa-avatar-ring")
        self._ring.set_halign(Gtk.Align.CENTER)
        self._ring.set_valign(Gtk.Align.CENTER)

        self._label = Gtk.Label()
        self._label.set_size_request(inner, inner)
        self._label.set_xalign(0.5)
        self._label.set_yalign(0.5)
        self._label.set_justify(Gtk.Justification.CENTER)
        self._label.add_css_class("wa-avatar")
        self._label.add_css_class("wa-avatar-md" if size >= 40 else "wa-avatar-sm")
        self._label.set_halign(Gtk.Align.CENTER)
        self._label.set_valign(Gtk.Align.CENTER)

        self._avatar = Adw.Avatar(size=inner, show_initials=False)
        self._avatar.set_visible(False)
        self._avatar.set_halign(Gtk.Align.CENTER)
        self._avatar.set_valign(Gtk.Align.CENTER)

        self._ring.append(self._label)
        self._ring.append(self._avatar)
        self.set_child(self._ring)

        self.set_color("#3584e4")
        self.set_name("?")

    def set_name(self, name: str) -> None:
        name = (name or "").strip()
        if name == self._name:
            return
        self._name = name
        self._label.set_text(initials_for(name))
        self._label.set_tooltip_text(name or None)
        self._avatar.set_tooltip_text(name or None)

    def set_color(self, color: str) -> None:
        new_class = _avatar_color_class(color)
        if new_class == self._color_class:
            return
        if self._color_class:
            self._label.remove_css_class(self._color_class)
            self._ring.remove_css_class(self._color_class)
        self._label.add_css_class(new_class)
        self._ring.add_css_class(new_class)
        self._color_class = new_class

    def set_picture(self, data: bytes | None) -> None:
        """Tampilkan foto profil; None berarti kembali ke inisial."""
        if data is self._picture:
            return
        if not data:
            self._picture = None
            self._avatar.set_visible(False)
            self._label.set_visible(True)
            return
        try:
            texture = Gdk.Texture.new_from_bytes(GLib.Bytes.new(data))
        except Exception:  # noqa: BLE001 - data rusak: tetap pakai inisial
            return
        self._picture = data
        self._avatar.set_custom_image(texture)
        self._avatar.set_visible(True)
        self._label.set_visible(False)
