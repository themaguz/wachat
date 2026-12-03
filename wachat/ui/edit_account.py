"""Dialog untuk menyunting nama dan warna akun yang sudah terpasang."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GObject, Gtk

from ..config import DEFAULT_COLORS

COLOR_NAMES = ["Biru", "Kuning", "Hijau", "Oranye", "Ungu", "Merah"]


class EditAccountDialog(Adw.Dialog):
    __gsignals__ = {
        # (label baru, warna hex)
        "submitted": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
    }

    def __init__(self, label: str = "", color: str = DEFAULT_COLORS[0]):
        super().__init__(title="Edit akun", content_width=400)
        self.set_follows_content_size(True)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        title = Gtk.Label(label="Edit informasi akun", xalign=0)
        title.add_css_class("title-2")
        box.append(title)

        note = Gtk.Label(
            label=(
                "Nama dan warna hanya memengaruhi tampilan di aplikasi ini; "
                "tidak mengubah apa pun di WhatsApp."
            ),
            xalign=0,
            wrap=True,
        )
        note.add_css_class("row-snippet")
        box.append(note)

        box.append(self._field_label("Nama akun"))
        self._label_entry = Gtk.Entry()
        self._label_entry.set_text(label or "")
        self._label_entry.connect("activate", self._on_submit)
        box.append(self._label_entry)

        box.append(self._field_label("Warna penanda"))
        self._color_dropdown = Gtk.DropDown(model=Gtk.StringList.new(COLOR_NAMES))
        try:
            self._color_dropdown.set_selected(
                DEFAULT_COLORS.index(color) % len(DEFAULT_COLORS)
            )
        except ValueError:
            self._color_dropdown.set_selected(0)
        box.append(self._color_dropdown)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        buttons.set_margin_top(6)

        cancel = Gtk.Button(label="Batal")
        cancel.connect("clicked", lambda *_: self.close())
        save = Gtk.Button(label="Simpan")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_submit)
        buttons.append(cancel)
        buttons.append(save)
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
        index = self._color_dropdown.get_selected()
        color = DEFAULT_COLORS[index % len(DEFAULT_COLORS)]
        self.emit("submitted", label, color)