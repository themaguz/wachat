"""Dialog Legal & Privasi: transparansi untuk aplikasi klien tidak resmi."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gtk

from ..config import APP_NAME, config_dir, data_dir, display_path

_SECTIONS = [
    (
        "Bukan klien resmi WhatsApp",
        "Wachat adalah klien pihak ketiga yang dikembangkan secara independen. "
        "Aplikasi ini tidak berafiliasi dengan, didukung oleh, atau disponsori "
        "WhatsApp LLC maupun Meta Platforms, Inc. \u201cWhatsApp\u201d adalah merek "
        "dagang pemiliknya masing-masing.",
    ),
    (
        "Risiko terhadap akun Anda",
        "Penggunaan klien tidak resmi dapat melanggar Ketentuan Layanan WhatsApp "
        "dan berisiko menyebabkan nomor Anda dibatasi atau diblokir permanen. "
        "Gunakan dengan penuh kesadaran dan risiko Anda sendiri.",
    ),
    (
        "Data yang disimpan di perangkat",
        "Semua data (konfigurasi akun, riwayat pesan, kontak, dan foto profil) "
        "disimpan secara lokal di komputer Anda dan tidak dikirim ke server "
        "pihak ketiga mana pun oleh aplikasi ini.",
    ),
    (
        "Lokasi penyimpanan",
        f"Konfigurasi: {display_path(config_dir())}\n"
        f"Data & database: {display_path(data_dir())}",
    ),
    (
        "Sesi perangkat tertaut",
        "Kredensial sesi WhatsApp disimpan secara lokal agar Anda tidak perlu "
        "memindai QR setiap kali membuka aplikasi. Menghapus akun dari aplikasi "
        "akan menghapus data sesi tersebut dari perangkat ini.",
    ),
    (
        "Lisensi",
        f"{APP_NAME} dirilis dengan lisensi MIT. Anda bebas menggunakan, "
        "memodifikasi, dan mendistribusikan ulang sesuai ketentuan lisensi "
        "tersebut.",
    ),
    (
        "Tanpa jaminan",
        "Perangkat lunak ini disediakan \u201csebagaimana adanya\u201d, tanpa jaminan "
        "dalam bentuk apa pun. Pengembang tidak bertanggung jawab atas kehilangan "
        "data, pesan yang gagal terkirim, atau pemblokiran akun.",
    ),
]


class LegalDialog(Adw.Dialog):
    def __init__(self):
        super().__init__(title="Legal & Privasi", content_width=560, content_height=560)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(True)
        toolbar.add_top_bar(header)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(18)
        box.set_margin_bottom(18)
        box.set_margin_start(18)
        box.set_margin_end(18)

        intro = Gtk.Label(
            label=(
                "Harap baca informasi berikut sebelum menggunakan aplikasi. "
                "Dengan melanjutkan, Anda memahami dan menerima ketentuannya."
            ),
            xalign=0,
            wrap=True,
        )
        intro.add_css_class("row-snippet")
        box.append(intro)

        for heading, body in _SECTIONS:
            title = Gtk.Label(label=heading, xalign=0, wrap=True)
            title.add_css_class("heading")
            box.append(title)

            text = Gtk.Label(label=body, xalign=0, wrap=True)
            text.set_selectable(True)
            box.append(text)

        scroller.set_child(box)
        toolbar.set_content(scroller)
        self.set_child(toolbar)