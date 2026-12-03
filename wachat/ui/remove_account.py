"""Dialog untuk menghapus (melepas) satu akun WhatsApp.

Menghapus akun berarti: perangkat dilepas di sisi WhatsApp, berkas sesi
dibuang, dan data lokal (obrolan/pesan) dibersihkan. Karena itu dialog ini
memperingatkan pengguna dengan jelas sebelum melanjutkan.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GObject, Gtk


class RemoveAccountDialog(Adw.Dialog):
    __gsignals__ = {
        # akun yang ingin dihapus
        "remove-requested": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, accounts: list[tuple[str, str]]):
        super().__init__(title="Hapus akun", content_width=460)
        self.set_follows_content_size(True)
        self._ids = [account_id for account_id, _label in accounts]

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        title = Gtk.Label(label="Hapus akun WhatsApp", xalign=0)
        title.add_css_class("title-2")
        box.append(title)

        note = Gtk.Label(
            label=(
                "Akun akan dilepas dari ponsel (keluar dari Perangkat Tertaut) dan "
                "seluruh riwayat obrolannya di aplikasi ini dihapus. Tindakan ini "
                "tidak bisa dibatalkan.\n\n"
                "Setelah dihapus, akun tidak akan diminta scan QR lagi saat "
                "aplikasi dibuka."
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
        confirm = Gtk.Button(label="Hapus akun")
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
        self.emit("remove-requested", self._ids[index])
        self.close()
