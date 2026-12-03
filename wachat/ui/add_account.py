"""Dialog untuk menambah akun WhatsApp tanpa mengedit TOML manual."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GObject, Gtk

from ..config import DEFAULT_COLORS

COLOR_NAMES = ["Biru", "Kuning", "Hijau", "Oranye", "Ungu", "Merah"]


class AddAccountDialog(Adw.Dialog):
    __gsignals__ = {
        # (label, session, warna hex)
        "submitted": (GObject.SignalFlags.RUN_FIRST, None, (str, str, str)),
    }

    def __init__(self):
        super().__init__(title="Tambah akun WhatsApp", content_width=420)
        self.set_follows_content_size(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        title = Gtk.Label(label="Hubungkan nomor WhatsApp", xalign=0)
        title.add_css_class("title-2")
        box.append(title)

        note = Gtk.Label(
            label=(
                "Setelah ditambahkan, jendela QR akan muncul. Buka WhatsApp di ponsel "
                "\u2192 Perangkat tertaut \u2192 Tautkan perangkat."
            ),
            xalign=0,
            wrap=True,
        )
        note.add_css_class("row-snippet")
        box.append(note)

        box.append(self._field_label("Nama akun"))
        self._label_entry = Gtk.Entry()
        self._label_entry.set_placeholder_text("Nomor 1")
        self._label_entry.set_text("Nomor 1")
        self._label_entry.connect("activate", self._on_submit)
        box.append(self._label_entry)

        box.append(self._field_label("Nama sesi (opsional)"))
        self._session_entry = Gtk.Entry()
        self._session_entry.set_placeholder_text("otomatis dari nama akun")
        box.append(self._session_entry)

        box.append(self._field_label("Warna penanda"))
        colors = Gtk.StringList.new(COLOR_NAMES)
        self._color_dropdown = Gtk.DropDown(model=colors)
        self._color_dropdown.set_selected(0)
        box.append(self._color_dropdown)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        buttons.set_margin_top(6)

        cancel = Gtk.Button(label="Batal")
        cancel.connect("clicked", lambda *_: self.close())
        add = Gtk.Button(label="Tambah dan tautkan")
        add.add_css_class("suggested-action")
        add.connect("clicked", self._on_submit)
        buttons.append(cancel)
        buttons.append(add)
        box.append(buttons)

        self.set_child(box)

    @staticmethod
    def _field_label(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("heading")
        return label

    def _on_submit(self, _widget) -> None:
        label = self._label_entry.get_text().strip()
        if not label:
            self._label_entry.grab_focus()
            return
        session = self._session_entry.get_text().strip()
        index = self._color_dropdown.get_selected()
        color = DEFAULT_COLORS[index % len(DEFAULT_COLORS)]
        self.emit("submitted", label, session, color)
