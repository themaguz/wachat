"""Tema aplikasi.

Semua CSS dimuat lewat satu provider global. Saat tema diganti, isi provider
ditimpa dengan CSS baru sehingga jendela utama *dan* dialog ikut berubah
tanpa perlu menambahkan kelas tema ke setiap widget.
"""

from __future__ import annotations

THEME_DEFAULT = "default"
THEME_DARK = "dark"
THEME_NEO = "neo"
THEME_NEO_DARK = "neo-dark"
THEME_WHATSAPP = "whatsapp"

THEMES = (
    (THEME_DEFAULT, "Default"),
    (THEME_DARK, "Gelap"),
    (THEME_NEO, "Neobrutalism"),
    (THEME_NEO_DARK, "Neobrutalism Dark"),
    (THEME_WHATSAPP, "Whatsapp"),
)
THEME_IDS = {theme for theme, _label in THEMES}

BASE_CSS = """
.avatar-initials {
    color: #ffffff;
    font-weight: 700;
    font-size: 15px;
}

.row-title { font-weight: 600; }
/* Warna eksplisit, bukan opacity: opacity memaksa GTK merender lapisan
   offscreen per baris dan itu berat saat daftar digulir. */
.row-snippet { color: alpha(currentColor, 0.62); font-size: 0.92em; }
.row-time { color: alpha(currentColor, 0.55); font-size: 0.78em; }
.row-unread .row-title { font-weight: 800; }
.row-unread .row-snippet { color: alpha(currentColor, 0.82); }

/* Baris daftar chat: tanpa padding bawaan Gtk.ListBox. */
.wa-chat-list > row { padding: 0; }

/* Sedikit warna aksen supaya daftar chat tidak tampak putih polos. */
.chat-sidebar { background-color: alpha(@accent_bg_color, 0.07); }

/* Avatar bulat berwarna akun; kelas warna dibuat dinamis oleh avatar.py. */
.wa-avatar { border-radius: 9999px; font-weight: 700; }
.wa-avatar-md { font-size: 15px; }
.wa-avatar-sm { font-size: 13px; }

.unread-badge {
    background: @accent_bg_color;
    color: @accent_fg_color;
    border-radius: 999px;
    padding: 1px 6px;
    font-size: 0.75em;
    font-weight: 700;
    min-width: 14px;
}

/* Cincin berwarna akun mengelilingi avatar. Padding = tebal border (3px);
   warna latar cincin diisi kelas dinamis dari avatar.py sesuai profil akun. */
.wa-avatar-ring {
    border-radius: 9999px;
    padding: 3px;
}

/* Isi popover menu akun. Popover ini ditempel ke tombol di headerbar, dan di
   GTK4 popover adalah anak dari widget pemicunya sehingga aturan
   `headerbar button` (mis. teks putih) ikut bocor ke isi popover. Paksa warna
   teks/ikon mengikuti konteks popover agar tetap terbaca di semua tema. */
.account-popover button,
.account-popover menubutton,
.account-popover button image,
.account-popover menubutton image {
    color: inherit;
}
.account-popover button:hover,
.account-popover menubutton:hover {
    background-color: alpha(currentColor, 0.08);
}

.chat-header {
    padding: 10px 14px;
    border-bottom: 1px solid alpha(@borders, 0.7);
    background-color: alpha(@accent_bg_color, 0.05);
}
.chat-title { font-weight: 700; font-size: 1.05em; }

.bubble-in {
    background: alpha(currentColor, 0.09);
    padding: 8px 12px;
    border-radius: 14px;
}
.bubble-out {
    background: @accent_bg_color;
    color: @accent_fg_color;
    padding: 8px 12px;
    border-radius: 14px;
}
.bubble-sender {
    font-size: 0.78em;
    font-weight: 600;
    color: alpha(currentColor, 0.7);
    margin-left: 6px;
}
.bubble-status { font-size: 0.72em; color: alpha(currentColor, 0.55); margin-right: 4px; }
.bubble-status.error { color: #e01b24; }

/* Gelembung berisi media: padding kecil, teks caption tetap nyaman dibaca. */
.bubble-media { padding: 5px 6px; }
.bubble-media .bubble-text { padding: 2px 6px 3px; }
.media-meta { font-size: 0.92em; }
.media-sub { font-size: 0.78em; color: alpha(currentColor, 0.62); }
.media-play {
    color: #ffffff;
    background: alpha(#000000, 0.45);
    border-radius: 999px;
    padding: 8px;
}

.composer {
    padding: 10px 14px;
    border-top: 1px solid alpha(@borders, 0.7);
}

/* Daftar kontak memakai Gtk.ListView agar tetap ringan untuk buku telepon
   besar. Padding baris diatur di widget, bukan di sini. */
.contact-row { padding: 8px 10px; }
"""

DARK_CSS = """
/* Tema gelap mengandalkan Adw.StyleManager, dengan sedikit penyesuaian
   kontras untuk elemen kustom aplikasi. */
.chat-sidebar { background-color: alpha(@accent_bg_color, 0.12); }
.chat-header { background-color: alpha(@accent_bg_color, 0.10); }
.bubble-in { background: alpha(currentColor, 0.14); }
.row-snippet { color: alpha(currentColor, 0.70); }
.row-time { color: alpha(currentColor, 0.62); }
.media-sub { color: alpha(currentColor, 0.70); }
"""

NEO_CSS = """
/* Neobrutalism: warna blok, garis hitam tebal, dan bayangan padat. */
window {
    background-color: #f4ecd8;
    color: #111111;
}

headerbar {
    background-color: #ffd166;
    border-bottom: 3px solid #111111;
    box-shadow: none;
    color: #111111;
}

headerbar button,
window button {
    background-color: #fffdf6;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 6px;
    box-shadow: 2px 2px 0 #111111;
}
headerbar button:hover,
window button:hover { background-color: #ffffff; }
headerbar button:active,
window button:active { box-shadow: none; }

window button.suggested-action {
    background-color: #4d9de0;
    color: #111111;
}
window button.destructive-action {
    background-color: #ff6b6b;
    color: #111111;
}
window button.flat {
    border: 0;
    box-shadow: none;
    background-color: transparent;
}

window entry,
window spinbutton,
window dropdown button,
window .card,
window list.boxed-list,
window popover > contents {
    background-color: #fffdf6;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 6px;
    box-shadow: none;
}

window .chat-sidebar {
    background-color: #ffe8a3;
    border-right: 3px solid #111111;
}
window .wa-chat-list > row {
    border-bottom: 2px solid #111111;
}
window .wa-chat-list > row:hover { background-color: #fff6d8; }
window .wa-chat-list > row:selected {
    background-color: #ff8fab;
    color: #111111;
}
window .wa-chat-list > row:selected .row-title,
window .wa-chat-list > row:selected .row-snippet,
window .wa-chat-list > row:selected .row-time { color: #111111; }

window .chat-header {
    background-color: #9be7c4;
    border-bottom: 3px solid #111111;
}
window .composer {
    background-color: #f4ecd8;
    border-top: 3px solid #111111;
}
window .bubble-in {
    background-color: #fffdf6;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 6px;
    box-shadow: 3px 3px 0 #111111;
}
window .bubble-out {
    background-color: #ffd166;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 6px;
    box-shadow: 3px 3px 0 #111111;
}
window .bubble-status,
window .media-sub,
window .row-snippet,
window .row-time { color: #3b3b3b; }

window .unread-badge {
    background-color: #111111;
    color: #ffd166;
    border: 1px solid #111111;
    border-radius: 999px;
}
window .wa-avatar { border: 2px solid #111111; }
window .chat-title { font-weight: 800; }
window .media-play {
    background: #111111;
    color: #ffd166;
}

window listview > row {
    border-bottom: 2px solid #111111;
    background-color: transparent;
}
window listview > row:hover { background-color: #fff6d8; }
window listview > row:selected {
    background-color: #ff8fab;
    color: #111111;
}

/* Popover menu (tiga titik): teks gelap di atas latar krem. */
window popover > contents {
    background-color: #fffdf6;
    color: #111111;
    border: 2px solid #111111;
    border-radius: 6px;
}
window popover label,
window popover modelbutton,
window popover menuitem { color: #111111; }
"""

WHATSAPP_CSS = """
/* Tema WhatsApp: hijau khas aplikasi pesan, latar krem hangat. */
window {
    background-color: #efeae2;
    color: #111b21;
}
headerbar {
    background-color: #008069;
    color: #ffffff;
    box-shadow: none;
}
headerbar label { color: #ffffff; }
headerbar button {
    background-color: transparent;
    color: #ffffff;
    box-shadow: none;
}
headerbar button:hover { background-color: alpha(#ffffff, 0.15); }

window .chat-sidebar {
    background-color: #ffffff;
    border-right: 1px solid #e9edef;
}
window .wa-chat-list > row:hover { background-color: #f0f2f5; }
window .wa-chat-list > row:selected { background-color: #e9edef; }
window .wa-chat-list > row:selected .row-title,
window .wa-chat-list > row:selected .row-snippet,
window .wa-chat-list > row:selected .row-time { color: #111b21; }

window .chat-header {
    background-color: #008069;
    border-bottom: 1px solid #016e5c;
}
window .chat-header label,
window .chat-header .chat-title { color: #ffffff; }

window .composer {
    background-color: #f0f2f5;
    border-top: 1px solid #e9edef;
}

window .bubble-in {
    background-color: #ffffff;
    color: #111b21;
    border-radius: 12px;
}
window .bubble-out {
    background-color: #d9fdd3;
    color: #111b21;
    border-radius: 12px;
}
window .row-title { color: #111b21; }
window .row-snippet,
window .row-time,
window .bubble-status,
window .media-sub { color: #667781; }

window .unread-badge { background-color: #25d366; color: #ffffff; }

/* Popover menu (tiga titik): paksa teks gelap di atas latar putih.
   Tanpa aturan ini warna putih dari headerbar ikut terbawa ke menu
   sehingga tulisannya tak terlihat. */
window popover > contents {
    background-color: #ffffff;
    color: #111b21;
    border: 1px solid #e9edef;
}
window popover label,
window popover modelbutton,
window popover menuitem { color: #111b21; }
"""

NEO_DARK_CSS = """
/* Neobrutalism Dark: blok gelap, garis terang tebal, bayangan padat. */
window {
    background-color: #141414;
    color: #f5f5f5;
}
headerbar {
    background-color: #1f1f1f;
    border-bottom: 3px solid #f5f5f5;
    box-shadow: none;
    color: #f5f5f5;
}
headerbar label { color: #f5f5f5; }
headerbar button,
window button {
    background-color: #262626;
    color: #f5f5f5;
    border: 2px solid #f5f5f5;
    border-radius: 6px;
    box-shadow: 2px 2px 0 #fcd34d;
}
headerbar button:hover,
window button:hover { background-color: #333333; }
headerbar button:active,
window button:active { box-shadow: none; }
window button.suggested-action {
    background-color: #fcd34d;
    color: #141414;
    border-color: #141414;
}
window button.suggested-action label { color: #141414; }
window button.destructive-action {
    background-color: #ff6b6b;
    color: #141414;
}
window button.flat {
    border: 0;
    box-shadow: none;
    background-color: transparent;
}

window entry,
window spinbutton,
window dropdown button,
window .card,
window list.boxed-list,
window popover > contents {
    background-color: #1c1c1c;
    color: #f5f5f5;
    border: 2px solid #f5f5f5;
    border-radius: 6px;
    box-shadow: none;
}

window .chat-sidebar {
    background-color: #191919;
    border-right: 3px solid #f5f5f5;
}
window .wa-chat-list > row { border-bottom: 2px solid #3a3a3a; }
window .wa-chat-list > row:hover { background-color: #262626; }
window .wa-chat-list > row:selected {
    background-color: #ff8fab;
    color: #141414;
}
window .wa-chat-list > row:selected .row-title,
window .wa-chat-list > row:selected .row-snippet,
window .wa-chat-list > row:selected .row-time { color: #141414; }

window .chat-header {
    background-color: #232323;
    border-bottom: 3px solid #fcd34d;
}
window .composer {
    background-color: #141414;
    border-top: 3px solid #f5f5f5;
}
window .bubble-in {
    background-color: #1f1f1f;
    color: #f5f5f5;
    border: 2px solid #f5f5f5;
    border-radius: 6px;
    box-shadow: 3px 3px 0 #fcd34d;
}
window .bubble-out {
    background-color: #fcd34d;
    color: #141414;
    border: 2px solid #141414;
    border-radius: 6px;
    box-shadow: 3px 3px 0 #f5f5f5;
}
window .bubble-status,
window .media-sub,
window .row-snippet,
window .row-time { color: #b8b8b8; }

window .unread-badge {
    background-color: #fcd34d;
    color: #141414;
    border: 1px solid #141414;
    border-radius: 999px;
}
window .wa-avatar { border: 2px solid #f5f5f5; }
window .chat-title { font-weight: 800; }
window .media-play { background: #000000; color: #fcd34d; }

window listview > row {
    border-bottom: 2px solid #3a3a3a;
    background-color: transparent;
}
window listview > row:hover { background-color: #262626; }
window listview > row:selected {
    background-color: #ff8fab;
    color: #141414;
}

/* Popover menu (tiga titik): teks terang di atas latar gelap. */
window popover > contents {
    background-color: #1c1c1c;
    color: #f5f5f5;
    border: 2px solid #f5f5f5;
    border-radius: 6px;
}
window popover label,
window popover modelbutton,
window popover menuitem { color: #f5f5f5; }
"""

_THEME_CSS = {
    THEME_DEFAULT: "",
    THEME_DARK: DARK_CSS,
    THEME_NEO: NEO_CSS,
    THEME_NEO_DARK: NEO_DARK_CSS,
    THEME_WHATSAPP: WHATSAPP_CSS,
}


def css_for_theme(theme: str) -> str:
    """CSS lengkap untuk tema yang diminta; tema tak dikenal = default."""
    return BASE_CSS + "\n" + _THEME_CSS.get(theme, "")


__all__ = [
    "THEMES",
    "THEME_DARK",
    "THEME_DEFAULT",
    "THEME_IDS",
    "THEME_NEO",
    "THEME_NEO_DARK",
    "THEME_WHATSAPP",
    "css_for_theme",
]
