"""Jendela utama: satu daftar chat untuk semua akun."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, Gtk

from .account_manager import AccountManager
from .accounts import create_account
from .accounts.base import AccountState
from .assets import ICON_NAME, NOTIF_ICON_NAME
from .config import (
    APP_ID,
    APP_VERSION,
    AccountConfig,
    append_account,
    remove_account as remove_account_config,
    unique_account_id,
)
from .models import Conversation
from .ui.add_account import AddAccountDialog
from .ui.avatar import ColorDot
from .ui.chat_list import ChatList
from .ui.chat_view import ChatView
from .ui.edit_account import EditAccountDialog
from .ui.new_chat import NewChatDialog
from .ui.quick_chat import AutoReplyDialog, QuickMessagePicker
from .ui.relink import RelinkDialog
from .ui.remove_account import RemoveAccountDialog
from .ui.theme import THEMES
from .ui.tray import TrayIcon


class MainWindow(Adw.ApplicationWindow):
    def __init__(self, application: Adw.Application, manager: AccountManager):
        super().__init__(
            application=application,
            title="Wachat",
            default_width=1040,
            default_height=720,
        )
        self.manager = manager
        self._active: Conversation | None = None
        self._account_filter_id: str | None = None
        self._qr_dialog: Adw.Dialog | None = None
        self._sync_toast: Adw.Toast | None = None
        self._history_check_id: int | None = None
        self._subtitle_id: int | None = None
        self._account_states: dict[str, str] = {}
        self._tray: TrayIcon | None = None
        self._force_close = False
        self.set_icon_name(ICON_NAME)
        self._build_ui()
        self._connect_manager()
        self._setup_tray()
        self.connect("close-request", self._on_close_request)
        self._update_subtitle()

    # -- UI -----------------------------------------------------------------

    def _build_ui(self) -> None:
        header = Adw.HeaderBar()

        self._new_chat_button = Gtk.Button()
        self._new_chat_button.add_css_class("suggested-action")
        self._new_chat_button.set_tooltip_text("Obrolan baru (Ctrl+N)")
        self._new_chat_button.connect("clicked", lambda *_: self.show_new_chat())
        new_chat_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        new_chat_box.append(Gtk.Image.new_from_icon_name("list-add-symbolic"))
        new_chat_box.append(Gtk.Label(label="Obrolan Baru"))
        self._new_chat_button.set_child(new_chat_box)
        header.pack_start(self._new_chat_button)

        self._window_title = Adw.WindowTitle(title=f"Wachat v{APP_VERSION}", subtitle="")
        header.set_title_widget(self._window_title)

        # Menu akun: pengganti dropdown filter. Berisi pemilih filter, aksi
        # per-akun (edit/putuskan/hapus), dan pintu masuk tambah akun.
        self._account_menu_button = Gtk.MenuButton()
        self._account_menu_button.set_tooltip_text("Kelola akun")
        account_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        account_box.append(Gtk.Image.new_from_icon_name("system-users-symbolic"))
        self._account_button_label = Gtk.Label(label="Semua akun")
        account_box.append(self._account_button_label)
        self._account_menu_button.set_child(account_box)
        self._account_popover = Gtk.Popover()
        self._account_popover.add_css_class("account-popover")
        self._account_menu_button.set_popover(self._account_popover)

        menu = Gio.Menu()
        menu.append("Obrolan baru", "app.new-chat")
        menu.append("Quick Chat\u2026", "app.quick-chat")

        theme_menu = Gio.Menu()
        for theme_id, label in THEMES:
            item = Gio.MenuItem.new(label, None)
            item.set_action_and_target_value(
                "app.theme", GLib.Variant("s", theme_id)
            )
            theme_menu.append_item(item)
        menu.append_submenu("Tema", theme_menu)

        menu.append("Tentang Wachat", "app.about")
        menu.append("Legal & Privasi", "app.legal")
        menu.append("Keluar", "app.quit")
        menu_button = Gtk.MenuButton(icon_name="open-menu-symbolic")
        menu_button.set_menu_model(menu)
        menu_button.set_tooltip_text("Menu utama")
        header.pack_end(menu_button)

        header.pack_end(self._account_menu_button)
        self._rebuild_account_menu()

        self._chat_list = ChatList(self.manager)
        self._chat_list.connect("conversation-activated", self._on_conversation_activated)
        self._chat_list.connect("delete-requested", self._on_delete_requested)

        self._chat_view = ChatView()
        self._chat_view.set_has_accounts(bool(self.manager.accounts))
        self._chat_view.connect("send-requested", self._on_send_requested)
        self._chat_view.connect("media-requested", self._on_media_requested)
        self._chat_view.connect("delete-requested", self._on_delete_requested)
        self._chat_view.connect("mark-read-requested", self._on_mark_read_requested)
        self._chat_view.connect(
            "quick-chat-requested", self._on_quick_chat_requested
        )
        self._chat_view.connect("auto-reply-requested", self._on_auto_reply_requested)
        self._chat_view.connect(
            "add-account-requested", lambda *_: self.show_add_account()
        )

        paned = Gtk.Paned(orientation=Gtk.Orientation.HORIZONTAL)
        paned.set_start_child(self._chat_list)
        paned.set_end_child(self._chat_view)
        paned.set_position(330)
        paned.set_resize_start_child(False)
        paned.set_shrink_start_child(False)

        self._toasts = Adw.ToastOverlay()
        self._toasts.set_child(paned)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(header)
        toolbar.set_content(self._toasts)
        self.set_content(toolbar)

    def _rebuild_account_menu(self) -> None:
        """Susun ulang isi popover akun (filter, aksi per akun, tambah akun)."""
        if self._account_filter_id is not None and self._account_filter_id not in self.manager.accounts:
            self._account_filter_id = None
            self._chat_list.set_account_filter(None)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        all_btn = self._build_filter_button(None, "Semua akun", None)
        box.append(all_btn)

        for account in self.manager.accounts.values():
            box.append(self._build_account_row(account))

        if self.manager.accounts:
            separator = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
            separator.set_margin_top(4)
            separator.set_margin_bottom(4)
            box.append(separator)

        add_btn = Gtk.Button(label="Tambah akun WhatsApp\u2026")
        add_btn.add_css_class("flat")
        add_btn.set_halign(Gtk.Align.FILL)
        add_btn.connect("clicked", lambda *_: self._on_add_account_from_menu())
        box.append(add_btn)

        self._account_popover.set_child(box)
        self._update_account_button_label()

    def _build_filter_button(
        self, account_id: str | None, label: str, color: str | None
    ) -> Gtk.Button:
        """Tombol filter akun. Akun terpilih ditandai ikon centang, bukan warna
        latar, supaya teksnya tetap terbaca di semua tema (dulu kelas
        suggested-action membuat teks putih di atas latar putih)."""
        btn = Gtk.Button()
        btn.add_css_class("flat")
        btn.set_halign(Gtk.Align.FILL)
        btn.set_hexpand(True)

        content = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        if color is not None:
            content.append(ColorDot(color, size=12))
        title = Gtk.Label(label=label, xalign=0)
        title.set_hexpand(True)
        title.set_halign(Gtk.Align.START)
        content.append(title)
        if self._account_filter_id == account_id:
            check = Gtk.Image.new_from_icon_name("object-select-symbolic")
            content.append(check)

        btn.set_child(content)
        btn.connect(
            "clicked",
            lambda *_a, aid=account_id: self._on_account_filter_selected(aid),
        )
        return btn

    def _build_account_row(self, account) -> Gtk.Widget:  # noqa: ANN001
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
        row.append(self._build_filter_button(account.id, account.label, account.color))

        actions = Gtk.MenuButton(icon_name="window-close-symbolic")
        actions.add_css_class("flat")
        actions.set_tooltip_text(f"Aksi untuk {account.label}")
        actions.set_popover(self._build_account_actions(account))
        row.append(actions)
        return row

    def _build_account_actions(self, account) -> Gtk.Popover:  # noqa: ANN001
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        edit = Gtk.Button(label="Edit akun\u2026")
        edit.add_css_class("flat")
        edit.set_halign(Gtk.Align.FILL)
        edit.connect("clicked", lambda *_a: self._run_account_action(self._edit_account, account.id))
        box.append(edit)

        relink = Gtk.Button(label="Putuskan tautan\u2026")
        relink.add_css_class("flat")
        relink.set_halign(Gtk.Align.FILL)
        relink.connect("clicked", lambda *_a: self._run_account_action(self._relink_account, account.id))
        box.append(relink)

        remove = Gtk.Button(label="Hapus akun\u2026")
        remove.add_css_class("flat")
        remove.add_css_class("destructive-action")
        remove.set_halign(Gtk.Align.FILL)
        remove.connect(
            "clicked", lambda *_a: self._run_account_action(self.confirm_remove_account, account.id)
        )
        box.append(remove)

        popover.set_child(box)
        return popover

    def _run_account_action(self, action, account_id: str) -> None:
        """Tutup semua popover akun lalu jalankan aksi per akun."""
        self._account_popover.popdown()
        action(account_id)

    def _on_add_account_from_menu(self) -> None:
        self._account_popover.popdown()
        self.show_add_account()

    def _on_account_filter_selected(self, account_id: str | None) -> None:
        self._account_popover.popdown()
        self._set_filter(account_id)

    def _set_filter(self, account_id: str | None) -> None:
        self._account_filter_id = account_id
        self._chat_list.set_account_filter(account_id)
        self._rebuild_account_menu()

    def _update_account_button_label(self) -> None:
        if self._account_filter_id is None:
            label = "Semua akun"
        else:
            account = self.manager.accounts.get(self._account_filter_id)
            label = account.label if account else "Semua akun"
        self._account_button_label.set_text(label)

    # -- event manager ------------------------------------------------------

    def _connect_manager(self) -> None:
        self.manager.connect("conversation-added", self._on_conversation_added)
        self.manager.connect("conversation-updated", self._on_conversation_updated)
        self.manager.connect("conversation-removed", self._on_conversation_removed)
        self.manager.connect("history-imported", self._on_history_imported)
        self.manager.connect("message-added", self._on_message_added)
        self.manager.connect("message-updated", self._on_message_updated)
        self.manager.connect("media-updated", self._on_media_updated)
        self.manager.connect("account-state-changed", self._on_account_state)
        self.manager.connect("accounts-changed", self._on_accounts_changed)
        self.manager.connect("presence-changed", self._on_presence_changed)
        self.manager.connect("qr", self._on_qr)
        self.manager.connect("error", self._on_error)

    def _on_accounts_changed(self, _manager) -> None:
        self._rebuild_account_menu()
        self._chat_view.set_has_accounts(bool(self.manager.accounts))
        self._update_subtitle()

    def _on_presence_changed(self, _manager, _account_id: str) -> None:
        self._update_subtitle()

    def _on_conversation_added(self, _manager, _conversation) -> None:
        if self._sync_toast is not None:
            self._dismiss_sync_toast()
            if self._history_check_id is not None:
                GLib.source_remove(self._history_check_id)
                self._history_check_id = None
            self._toast("Riwayat chat dimuat")
        self._update_subtitle()

    def _on_conversation_updated(self, _manager, conversation) -> None:
        # Hanya header yang perlu diperbarui (mis. judul grup baru muncul).
        # Membangun ulang seluruh daftar pesan di sini akan menambah beban
        # berat setiap kali ada perubahan percakapan; pesan baru ditangani
        # lewat "message-added".
        if self._active is not None and conversation.key == self._active.key:
            self._active = conversation
            self._chat_view.update_header(conversation)
        self._update_subtitle()

    def _on_conversation_removed(self, _manager, conversation) -> None:
        if self._active is not None and self._active.key == conversation.key:
            self._active = None
            self._chat_view.clear()
        self._update_subtitle()

    def _on_history_imported(self, _manager, conversations) -> None:
        """Muat ulang pesan chat aktif bila riwayatnya baru saja diimpor."""
        if self._active is None:
            return
        for conversation in conversations:
            if conversation.key == self._active.key:
                self._active = conversation
                self._chat_view.show_conversation(
                    conversation, self.manager.get_messages(conversation)
                )
                break
        self._update_subtitle()

    def _on_message_added(self, _manager, conversation, message) -> None:
        self._chat_view.append_message(conversation, message)
        self._update_subtitle()
        if not message.from_me and (
            not self.is_active()
            or self._active is None
            or self._active.key != conversation.key
        ):
            self._notify(conversation, message)
        self._update_tray()

    def _on_message_updated(self, _manager, message) -> None:
        self._chat_view.update_message(message)

    def _on_media_updated(
        self, _manager, account_id: str, chat_jid: str, msg_id: str, info
    ) -> None:
        self._chat_view.update_media(account_id, chat_jid, msg_id, info)

    def _notify(self, conversation: Conversation, message) -> None:
        application = self.get_application()
        if application is None:
            return
        notification = Gio.Notification.new(conversation.title or "Wachat")
        body = conversation.snippet or (
            message.text or message.media_type or "Pesan baru"
        )
        notification.set_body(body)
        notification.set_icon(Gio.ThemedIcon.new(NOTIF_ICON_NAME))
        notification.set_default_action("app.present")
        application.send_notification(
            f"msg-{conversation.account_id}-{conversation.chat_jid}", notification
        )

    def _on_account_state(self, _manager, account_id: str, state: str) -> None:
        previous = self._account_states.get(account_id)
        self._account_states[account_id] = state
        self._update_subtitle()
        if state == AccountState.ONLINE.value:
            self._close_qr_dialog()
            if previous == AccountState.ONLINE.value:
                return
            account = self.manager.accounts.get(account_id)
            label = account.label if account else account_id
            self._toast(f"Akun {label} terhubung")
            self._start_history_watch(account)
        elif state == AccountState.ERROR.value:
            self._toast(f"Akun {account_id} gagal terhubung")

    # -- penantian riwayat --------------------------------------------------

    def _start_history_watch(self, account=None) -> None:  # noqa: ANN001
        if self.manager.store.get_n_items() > 0 or self._history_check_id is not None:
            return
        self._dismiss_sync_toast()
        # Sesi lama tanpa penautan baru tidak akan menerima history sync;
        # langsung tawarkan tautkan ulang.
        reused_session = bool(
            account is not None
            and getattr(account, "was_existing_session", False)
            and not getattr(account, "qr_shown", False)
        )
        if reused_session:
            self._show_relink_hint()
            return
        toast = Adw.Toast.new("Menyinkronkan riwayat chat\u2026")
        toast.set_timeout(0)
        self._toasts.add_toast(toast)
        self._sync_toast = toast
        self._history_check_id = GLib.timeout_add_seconds(25, self._check_history)

    def _dismiss_sync_toast(self) -> None:
        if self._sync_toast is not None:
            try:
                self._sync_toast.dismiss()
            except Exception:  # noqa: BLE001 - toast mungkin sudah hilang
                pass
            self._sync_toast = None

    def _show_relink_hint(self) -> None:
        toast = Adw.Toast.new(
            "Daftar chat masih kosong. WhatsApp hanya mengirim riwayat saat "
            "perangkat baru ditautkan."
        )
        toast.set_button_label("Tautkan ulang")
        toast.set_action_name("app.relink-account")
        toast.set_timeout(0)
        self._toasts.add_toast(toast)

    def _check_history(self) -> bool:
        self._history_check_id = None
        self._dismiss_sync_toast()
        if self.manager.store.get_n_items() > 0:
            return False
        if not any(
            account.state == AccountState.ONLINE
            for account in self.manager.accounts.values()
        ):
            return False
        self._show_relink_hint()
        return False

    def _on_error(self, _manager, account_id: str, text: str) -> None:
        self._toast(f"{account_id}: {text}")

    # -- aksi UI ------------------------------------------------------------

    def _on_conversation_activated(self, _chat_list: ChatList, conversation: Conversation | None) -> None:
        if conversation is None:
            # Seleksi kosong sering hanya efek sementara penyusunan ulang daftar
            # (mis. tepat setelah mengirim pesan). Bila daftar masih menganggap
            # obrolan ini aktif, jangan ditutup -- itu yang membuat pengguna
            # terlempar keluar setiap kali menulis. Pergantian filter yang
            # memang mengeluarkan chat akan menghapus active_key lebih dahulu.
            if self._active is not None and self._chat_list.active_key == self._active.key:
                return
            self._active = None
            self.manager.close_conversation()
            self._chat_view.clear()
            self._update_subtitle()
            return
        self._active = conversation
        self.manager.open_conversation(conversation)
        self._chat_view.show_conversation(
            conversation, self.manager.get_messages(conversation)
        )
        self._update_subtitle()

    def _on_send_requested(self, _chat_view: ChatView, text: str) -> None:
        if self._active is None:
            return
        self.manager.send(self._active, text)

    def _on_quick_chat_requested(self, _chat_view: ChatView) -> None:
        """Buka pemilih pesan cepat; pilihan yang dipilih langsung terkirim."""
        if self._active is None:
            return
        dialog = QuickMessagePicker(self.manager)
        dialog.connect("send-requested", self._on_quick_message_chosen)
        dialog.present(self)

    def _on_quick_message_chosen(self, _dialog, text: str) -> None:
        if self._active is None or not text:
            return
        self.manager.send(self._active, text)

    def _on_auto_reply_requested(self, _chat_view: ChatView, conversation) -> None:  # noqa: ANN001
        if conversation is None:
            return
        dialog = AutoReplyDialog(self.manager, conversation)
        dialog.present(self)

    def show_quick_chat(self) -> None:
        """Buka pengelolaan Quick Chat (pesan cepat & balasan otomatis)."""
        from .ui.quick_chat import QuickChatDialog

        QuickChatDialog(self.manager).present(self)

    def _on_media_requested(self, _chat_view: ChatView, path: str, caption: str) -> None:
        if self._active is None:
            return
        self.manager.send_media(self._active, path, caption=caption)

    # -- kelola obrolan -----------------------------------------------------

    def _on_mark_read_requested(self, _source, conversation: Conversation) -> None:
        if conversation is not None:
            self.manager.mark_conversation_read(conversation)

    def _on_delete_requested(self, _source, conversation: Conversation) -> None:
        if conversation is None:
            return
        title = conversation.title or "obrolan ini"
        dialog = Adw.AlertDialog(
            heading="Hapus obrolan?",
            body=(
                f"Seluruh pesan pada \u201c{title}\u201d akan dihapus dari aplikasi "
                "ini. Pesan di ponsel tidak terpengaruh."
            ),
        )
        dialog.add_response("cancel", "Batal")
        dialog.add_response("delete", "Hapus")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_delete_response, conversation)
        dialog.present(self)

    def _on_delete_response(self, _dialog, response: str, conversation) -> None:
        if response != "delete":
            return
        self.manager.delete_conversation(conversation)
        self._toast("Obrolan dihapus")

    # -- obrolan baru -------------------------------------------------------

    def show_new_chat(self) -> None:
        if not self.manager.accounts:
            self._toast("Tambahkan akun WhatsApp terlebih dahulu.")
            return
        dialog = NewChatDialog(self.manager)
        dialog.connect("contact-selected", self._on_new_contact)
        dialog.present(self)

    def _on_new_contact(
        self, _dialog, account_id: str, chat_jid: str, title: str
    ) -> None:
        conversation = self.manager.start_conversation(account_id, chat_jid, title)
        if conversation is None:
            self._toast("Tidak bisa membuka obrolan itu.")
            return
        self._active = conversation
        self.manager.open_conversation(conversation)
        self._chat_view.show_conversation(
            conversation, self.manager.get_messages(conversation)
        )
        self._chat_list.select(conversation)
        self._update_subtitle()

    # -- tray ---------------------------------------------------------------

    def _setup_tray(self) -> None:
        tray = TrayIcon(self._present_window, self._quit_from_tray)
        if tray.start():
            self._tray = tray
        self._update_tray()

    def _present_window(self) -> None:
        self.present()

    def _on_close_request(self, _window) -> bool:
        """Tutup jendela = sembunyikan ke tray, bukan keluar aplikasi.

        Bila tidak ada host tray yang aktif, jendela dibiarkan tertutup
        seperti biasa supaya aplikasi tidak "hilang" tanpa cara dibuka lagi.
        """
        if self._force_close or self._tray is None or not self._tray.available:
            return False
        self.set_visible(False)
        return True

    def _quit_from_tray(self) -> None:
        self._force_close = True
        application = self.get_application()
        if application is not None:
            application.quit()

    def shutdown(self) -> None:
        """Lepas ikon tray dengan rapi sebelum aplikasi benar-benar keluar."""
        if self._tray is not None:
            try:
                self._tray.stop()
            except Exception:  # noqa: BLE001 - saat keluar aplikasi
                pass
            self._tray = None

    def _update_tray(self) -> None:
        if self._tray is None:
            return
        unread = sum(
            self.manager.store.get_item(i).unread
            for i in range(self.manager.store.get_n_items())
        )
        self._tray.set_unread(unread > 0)

    # -- tambah akun --------------------------------------------------------

    def show_add_account(self) -> None:
        dialog = AddAccountDialog()
        dialog.connect("submitted", self._on_account_submitted)
        dialog.present(self)

    def _on_account_submitted(
        self, dialog: AddAccountDialog, label: str, session: str, color: str
    ) -> None:
        try:
            import neonize  # noqa: F401
        except ImportError:
            self._toast(
                "neonize belum terpasang. Jalankan ./setup.sh, lalu buka ulang aplikasi."
            )
            return

        application = self.get_application()
        config_file = getattr(application, "config_file", None)
        account_id = unique_account_id(label, self.manager.accounts)
        config = AccountConfig(
            id=account_id,
            label=label,
            backend="neonize",
            color=color,
            session=session or account_id,
        )
        try:
            append_account(config, config_file)
        except OSError as exc:
            self._toast(f"Gagal menyimpan konfigurasi: {exc}")
            return

        account = create_account(config)
        self.manager.add_account(account)
        self._chat_view.set_has_accounts(True)
        self._update_subtitle()
        dialog.close()
        self._toast(f"Akun {label} ditambahkan. Scan QR yang muncul.")
        try:
            account.connect()
        except Exception as exc:  # noqa: BLE001 - tampilkan di UI
            self._toast(str(exc))

    # -- tautkan ulang ------------------------------------------------------

    def show_relink_dialog(self) -> None:
        accounts = [
            (account.id, account.label)
            for account in self.manager.accounts.values()
            if hasattr(account, "request_relink")
        ]
        if not accounts:
            self._toast("Belum ada akun WhatsApp untuk ditautkan ulang.")
            return
        dialog = RelinkDialog(accounts)
        dialog.connect("relink-requested", self._on_relink_requested)
        dialog.present(self)

    def _on_relink_requested(self, dialog: RelinkDialog, account_id: str) -> None:
        dialog.close()
        account = self.manager.accounts.get(account_id)
        if account is None or not hasattr(account, "request_relink"):
            return
        self._toast(f"Memutus tautan {account.label}\u2026")
        account.request_relink()

    # -- edit / putuskan tautan akun ---------------------------------------

    def _edit_account(self, account_id: str) -> None:
        account = self.manager.accounts.get(account_id)
        if account is None:
            return
        dialog = EditAccountDialog(account.label, account.color)
        dialog.connect("submitted", self._on_edit_account_submitted, account_id)
        dialog.present(self)

    def _on_edit_account_submitted(
        self, dialog: EditAccountDialog, label: str, color: str, account_id: str
    ) -> None:
        if self.manager.update_account_meta(account_id, label, color):
            self._toast("Akun diperbarui")
        dialog.close()

    def _relink_account(self, account_id: str) -> None:
        account = self.manager.accounts.get(account_id)
        if account is None or not hasattr(account, "request_relink"):
            self._toast("Akun ini tidak mendukung penautan ulang.")
            return
        self._toast(f"Memutus tautan {account.label}\u2026")
        account.request_relink()

    def confirm_remove_account(self, account_id: str) -> None:
        self._on_remove_account_requested(None, account_id)

    # -- hapus akun ---------------------------------------------------------

    def show_remove_account(self) -> None:
        accounts = [(a.id, a.label) for a in self.manager.accounts.values()]
        if not accounts:
            self._toast("Belum ada akun untuk dihapus.")
            return
        dialog = RemoveAccountDialog(accounts)
        dialog.connect("remove-requested", self._on_remove_account_requested)
        dialog.present(self)

    def _on_remove_account_requested(self, _dialog, account_id: str) -> None:
        account = self.manager.accounts.get(account_id)
        label = account.label if account else account_id
        dialog = Adw.AlertDialog(
            heading=f"Hapus akun {label}?",
            body=(
                "Perangkat akan dilepas dan seluruh obrolan akun ini dihapus dari "
                "aplikasi. Setelah itu akun tidak akan meminta scan QR lagi. "
                "Tindakan ini tidak bisa dibatalkan."
            ),
        )
        dialog.add_response("cancel", "Batal")
        dialog.add_response("delete", "Hapus akun")
        dialog.set_response_appearance("delete", Adw.ResponseAppearance.DESTRUCTIVE)
        dialog.set_default_response("cancel")
        dialog.set_close_response("cancel")
        dialog.connect("response", self._on_remove_account_response, account_id)
        dialog.present(self)

    def _on_remove_account_response(self, _dialog, response: str, account_id: str) -> None:
        if response != "delete":
            return
        if not self.manager.remove_account(account_id):
            return
        application = self.get_application()
        config_file = getattr(application, "config_file", None)
        try:
            remove_account_config(account_id, config_file)
        except OSError as exc:
            self._toast(f"Gagal memperbarui konfigurasi: {exc}")
        self._account_states.pop(account_id, None)
        self._update_subtitle()
        self._toast("Akun dihapus")

    # -- status -------------------------------------------------------------

    def _update_subtitle(self) -> None:
        # Gabungkan beberapa perubahan dalam satu iterasi main loop menjadi
        # satu penghitungan, agar impor riwayat besar tidak jadi O(n^2).
        if self._subtitle_id is not None:
            return
        self._subtitle_id = GLib.idle_add(self._refresh_subtitle)

    def _refresh_subtitle(self) -> bool:
        self._subtitle_id = None
        self._update_tray()
        total = len(self.manager.accounts)
        self._window_title.set_title(f"Wachat v{APP_VERSION}")
        if total == 0:
            self._window_title.set_subtitle("Belum ada akun \u00b7 tambahkan nomor WhatsApp")
            return False
        active = self.manager.active_contact_count()
        unread = sum(
            self.manager.store.get_item(i).unread
            for i in range(self.manager.store.get_n_items())
        )
        parts = [
            f"Terhubung {total} Akun",
            f"{active} Kontak sedang Aktif",
        ]
        if unread:
            parts.append(f"{unread} belum dibaca")
        self._window_title.set_subtitle(" \u00b7 ".join(parts))
        return False

    def _toast(self, text: str) -> None:
        toast = Adw.Toast.new(text)
        toast.set_timeout(5)
        self._toasts.add_toast(toast)

    # -- QR -----------------------------------------------------------------

    def _close_qr_dialog(self) -> None:
        if self._qr_dialog is None:
            return
        try:
            self._qr_dialog.close()
        except Exception:  # noqa: BLE001 - dialog mungkin sudah tertutup
            pass
        self._qr_dialog = None

    def _on_qr(self, _manager, account_id: str, data: str) -> None:
        account = self.manager.accounts.get(account_id)
        label = account.label if account else account_id

        # WhatsApp memutar kode QR secara berkala; tutup dialog lama supaya
        # tidak menumpuk.
        self._close_qr_dialog()

        dialog = Adw.Dialog()
        dialog.set_title(f"Tautkan {label}")
        dialog.set_content_width(380)
        dialog.set_content_height(480)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        box.set_margin_top(20)
        box.set_margin_bottom(20)
        box.set_margin_start(20)
        box.set_margin_end(20)

        heading = Gtk.Label(label="Scan dengan WhatsApp")
        heading.add_css_class("title-2")
        box.append(heading)

        hint = Gtk.Label(
            label="Buka WhatsApp \u2192 Perangkat tertaut \u2192 Tautkan perangkat.",
            wrap=True,
            justify=Gtk.Justification.CENTER,
        )
        hint.add_css_class("row-snippet")
        box.append(hint)

        texture = _qr_texture(data)
        if texture is not None:
            picture = Gtk.Picture(paintable=texture, can_shrink=True)
            picture.set_size_request(280, 280)
            box.append(picture)
        else:
            raw = Gtk.Label(label=data)
            raw.set_selectable(True)
            raw.set_wrap(True)
            raw.add_css_class("monospace")
            box.append(raw)
            note = Gtk.Label(label="Pasang paket 'qrcode[pil]' untuk menampilkan QR.")
            note.add_css_class("row-snippet")
            box.append(note)

        dialog.set_child(box)
        dialog.present(self)
        self._qr_dialog = dialog


def _qr_texture(data: str) -> Gdk.Texture | None:
    """Render QR ke texture bila pustaka qrcode tersedia."""
    try:
        import qrcode
        from io import BytesIO
    except ImportError:
        return None
    try:
        image = qrcode.make(data)
        buffer = BytesIO()
        image.save(buffer, format="PNG")
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(buffer.getvalue()))
    except Exception:  # noqa: BLE001 - jangan gagalkan penautan
        return None


__all__ = ["MainWindow", "APP_ID"]
