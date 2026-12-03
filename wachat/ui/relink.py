"""Dialog untuk memutus tautan perangkat lalu menautkan ulang.

WhatsApp hanya mengirim riwayat chat saat sebuah perangkat baru ditautkan.
Menautkan ulang adalah cara sah untuk mengimpor daftar chat lama.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GObject, Gtk


class RelinkDialog(Adw.Dialog):
    __gsignals__ = {
        "relink-requested": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, accounts: list[tuple[str, str]]):
        super().__init__(title="Putuskan tautan", content_width=440)
        self.set_follows_content_size(True)
        self._ids = [account_id for account_id, _label in accounts]

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        title = Gtk.Label(label="Tautkan ulang untuk mengimpor riwayat", xalign=0)
        title.add_css_class("title-2")
        box.append(title)

        note = Gtk.Label(
            label=(
                "WhatsApp hanya mengirim daftar chat dan pesan lama saat perangkat "
                "baru ditautkan. Setelah diputuskan, jendela QR akan muncul lagi; "
                "scan dari ponsel untuk mengimpor riwayat.\n\n"
                "Percakapan yang sudah tersimpan di aplikasi ini tidak dihapus."
            ),
            xalign=0,
            wrap=True,
        )
        note.add_css_class("row-snippet")
        box.append(note)

        box.append(self._field_label("Akun"))
        labels = Gtk.StringList.new([label for _account_id, label in accounts])
        self._dropdown = Gtk.DropDown(model=labels)
        self._dropdown.set_selected(0)
        box.append(self._dropdown)

        buttons = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        buttons.set_halign(Gtk.Align.END)
        buttons.set_margin_top(6)

        cancel = Gtk.Button(label="Batal")
        cancel.connect("clicked", lambda *_: self.close())
        confirm = Gtk.Button(label="Putuskan & tautkan ulang")
        confirm.add_css_class("destructive-action")
        confirm.connect("clicked", self._on_confirm)
        buttons.append(cancel)
        buttons.append(confirm)
        box.append(buttons)

        self.set_child(box)

    @staticmethod
    def _field_label(text: str) -> Gtk.Label:
        label = Gtk.Label(label=text, xalign=0)
        label.add_css_class("heading")
        return label

    def _on_confirm(self, _widget) -> None:
        index = self._dropdown.get_selected()
        if not (0 <= index < len(self._ids)):
            return
        self.emit("relink-requested", self._ids[index])
