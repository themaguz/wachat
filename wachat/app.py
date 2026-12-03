"""Aplikasi GTK4 + libadwaita."""

from __future__ import annotations

import sys
from pathlib import Path

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .account_manager import AccountManager
from .accounts import create_account
from .assets import ICON_NAME, install_assets
from .config import (
    APP_ID,
    APP_NAME,
    APP_VERSION,
    db_path,
    load_accounts,
    load_theme,
    save_setting,
)
from .storage import Storage
from .ui.theme import (
    THEME_DARK,
    THEME_DEFAULT,
    THEME_IDS,
    THEME_NEO,
    THEME_NEO_DARK,
    THEME_WHATSAPP,
    css_for_theme,
)
from .window import MainWindow

class WachatApplication(Adw.Application):
    def __init__(self, config_file=None, database=None):
        super().__init__(application_id=APP_ID, flags=Gio.ApplicationFlags.DEFAULT_FLAGS)
        self._config_file = config_file
        self._database = database
        self._storage: Storage | None = None
        self._theme = THEME_DEFAULT
        self._css_provider: Gtk.CssProvider | None = None
        self.manager: AccountManager | None = None
        self.window: MainWindow | None = None

    @property
    def config_file(self):
        return self._config_file

    # -- siklus hidup -------------------------------------------------------

    def do_startup(self) -> None:
        Adw.Application.do_startup(self)
        self._theme = load_theme()
        if self._theme not in THEME_IDS:
            self._theme = THEME_DEFAULT
        self._apply_color_scheme()
        self._install_icons()
        self._load_css()
        self._install_actions()

    def do_activate(self) -> None:
        if self.window is not None:
            self.window.present()
            return

        try:
            account_configs = load_accounts(self._config_file)
        except ValueError as exc:
            self._show_fatal("Konfigurasi tidak valid", str(exc))
            return

        try:
            self._storage = Storage(self._database or db_path())
        except Exception as exc:  # noqa: BLE001 - tampilkan ke pengguna
            self._show_fatal("Tidak bisa membuka database", str(exc))
            return

        self.manager = AccountManager(self._storage)
        for account_config in account_configs:
            if not account_config.enabled:
                continue
            try:
                self.manager.add_account(create_account(account_config))
            except Exception as exc:  # noqa: BLE001
                print(f"lewati akun {account_config.id}: {exc}", file=sys.stderr)

        self.manager.load_history()
        # Panaskan cache kontak di latar belakang supaya dialog obrolan
        # baru/kontak terbuka seketika saat pertama kali diklik.
        self.manager.prime_contacts()
        self.window = MainWindow(self, self.manager)
        self.window.present()
        self.manager.connect_all()

    def do_shutdown(self) -> None:
        if self.window is not None:
            self.window.shutdown()
        if self.manager is not None:
            self.manager.shutdown()
        if self._storage is not None:
            self._storage.close()
            self._storage = None
        Adw.Application.do_shutdown(self)

    # -- aksi ---------------------------------------------------------------

    def _install_actions(self) -> None:
        actions = [
            ("about", self._on_about),
            ("add-account", self._on_add_account),
            ("remove-account", self._on_remove_account),
            ("new-chat", self._on_new_chat),
            ("quick-chat", self._on_quick_chat),
            ("relink-account", self._on_relink_account),
            ("legal", self._on_legal),
            ("present", self._on_present),
            ("quit", lambda *_: self.quit()),
        ]
        for name, callback in actions:
            action = Gio.SimpleAction.new(name, None)
            action.connect("activate", callback)
            self.add_action(action)

        theme_action = Gio.SimpleAction.new_stateful(
            "theme", GLib.VariantType.new("s"), GLib.Variant("s", self._theme)
        )
        theme_action.connect("activate", self._on_theme_selected)
        self.add_action(theme_action)

        self.set_accels_for_action("app.quit", ["<Primary>q"])
        self.set_accels_for_action("app.about", ["F1"])
        self.set_accels_for_action("app.new-chat", ["<Primary>n"])
        self.set_accels_for_action("app.add-account", ["<Primary><Shift>n"])
        self.set_accels_for_action("app.quick-chat", ["<Primary><Shift>q"])

    def _on_new_chat(self, *_args) -> None:
        if self.window is not None:
            self.window.show_new_chat()

    def _on_quick_chat(self, *_args) -> None:
        if self.window is not None:
            self.window.show_quick_chat()

    def _on_theme_selected(self, action: Gio.SimpleAction, parameter) -> None:
        if parameter is None:
            return
        theme = parameter.get_string()
        if theme not in THEME_IDS:
            return
        action.set_state(GLib.Variant("s", theme))
        self.set_theme(theme)

    def set_theme(self, theme: str) -> None:
        if theme not in THEME_IDS:
            return
        self._theme = theme
        save_setting("theme", theme)
        self._apply_color_scheme()
        if self._css_provider is not None:
            self._css_provider.load_from_string(css_for_theme(theme))
        for window in self.get_windows():
            window.queue_draw()

    def _apply_color_scheme(self) -> None:
        style_manager = Adw.StyleManager.get_default()
        if self._theme in (THEME_DARK, THEME_NEO_DARK):
            style_manager.set_color_scheme(Adw.ColorScheme.FORCE_DARK)
        elif self._theme in (
            THEME_DEFAULT,
            THEME_NEO,
            THEME_WHATSAPP,
        ):
            style_manager.set_color_scheme(Adw.ColorScheme.FORCE_LIGHT)

    def _on_present(self, *_args) -> None:
        if self.window is not None:
            self.window.present()

    def _on_add_account(self, *_args) -> None:
        if self.window is not None:
            self.window.show_add_account()

    def _on_remove_account(self, *_args) -> None:
        if self.window is not None:
            self.window.show_remove_account()

    def _on_relink_account(self, *_args) -> None:
        if self.window is not None:
            self.window.show_relink_dialog()

    def _on_about(self, *_args) -> None:
        dialog = Adw.AboutDialog(
            application_name=APP_NAME,
            application_icon=APP_ID,
            version=APP_VERSION,
            developer_name="Wachat",
            comments=(
                "Klien pesan WhatsApp multi-akun untuk desktop berbasis GTK4. "
                "Kelola beberapa nomor dalam satu jendela, lengkap dengan "
                "pesan cepat dan balasan otomatis.\n\n"
                "Aplikasi ini adalah klien tidak resmi dan tidak berafiliasi "
                "dengan WhatsApp LLC atau Meta Platforms, Inc. Penggunaan dapat "
                "melanggar Ketentuan Layanan WhatsApp dan berisiko membuat akun "
                "dibatasi. Gunakan dengan risiko Anda sendiri, tanpa jaminan apa pun."
            ),
            license_type=Gtk.License.MIT_X11,
        )
        dialog.present(self.window)

    def _on_legal(self, *_args) -> None:
        from .ui.legal import LegalDialog

        LegalDialog().present(self.window)

    # -- util ---------------------------------------------------------------

    def _install_icons(self) -> None:
        """Pasang ikon aplikasi/tray lalu daftarkan folder ikon pengguna.

        ``install_assets`` menyalin wachat.svg dan wachat_notif.svg ke
        ~/.local/share/icons/hicolor/scalable/apps dengan nama sesuai APP_ID,
        sehingga judul jendela, notifikasi, dan tray menemukan ikonnya.
        """
        try:
            install_assets()
        except Exception as exc:  # noqa: BLE001 - ikon opsional
            print(f"wachat: gagal memasang ikon: {exc}", file=sys.stderr)
        Gtk.Window.set_default_icon_name(ICON_NAME)
        display = Gdk.Display.get_default()
        if display is None:
            return
        icons_root = Path.home() / ".local" / "share" / "icons"
        if icons_root.is_dir():
            try:
                Gtk.IconTheme.get_for_display(display).add_search_path(
                    str(icons_root)
                )
            except Exception:  # noqa: BLE001
                pass

    def _load_css(self) -> None:
        provider = Gtk.CssProvider()
        self._css_provider = provider
        provider.load_from_string(css_for_theme(self._theme))
        display = Gdk.Display.get_default()
        if display is not None:
            Gtk.StyleContext.add_provider_for_display(
                display,
                provider,
                Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
            )

    def _show_fatal(self, heading: str, body: str) -> None:
        dialog = Adw.AlertDialog(heading=heading, body=body)
        dialog.add_response("close", "Tutup")
        dialog.set_default_response("close")
        dialog.connect("response", lambda *_: self.quit())
        dialog.present(None)
