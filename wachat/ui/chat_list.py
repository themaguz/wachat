"""Daftar percakapan gabungan dari semua akun."""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Gdk, GLib, GObject, Gtk, Pango

from ..account_manager import AccountManager
from ..models import Conversation
from .avatar import AvatarBadge
from .format import format_time


def _jid_user(jid: str) -> str:
    return (jid or "").split("@", 1)[0]


def _single_line(text: str) -> str:
    """Ratakan teks jadi satu baris: cuplikan pesan bisa berisi newline."""
    return " ".join((text or "").split())


class ChatRow(Gtk.ListBoxRow):
    """Satu baris daftar chat.

    Baris dibuat sekali per percakapan lalu dipakai terus. Gtk.ListView
    mendaur ulang widget saat scroll, dan pada mesin ini daur ulang itu
    membuat nama/cuplikan kadang hilang sesaat. Gtk.ListBox tidak mendaur
    ulang, jadi teks tidak pernah kosong saat digulir.
    """

    def __init__(self):
        super().__init__()
        self.set_activatable(True)
        self._conversation: Conversation | None = None
        self._handlers: list[tuple[object, int]] = []

        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        box.set_margin_top(8)
        box.set_margin_bottom(8)
        box.set_margin_start(10)
        box.set_margin_end(10)

        self.avatar = AvatarBadge(size=40)

        text_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text_box.set_hexpand(True)
        text_box.set_valign(Gtk.Align.CENTER)

        self.title_label = Gtk.Label(xalign=0)
        self.title_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.title_label.add_css_class("row-title")

        self.snippet_label = Gtk.Label(xalign=0)
        self.snippet_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.snippet_label.add_css_class("row-snippet")

        text_box.append(self.title_label)
        text_box.append(self.snippet_label)

        meta = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        meta.set_valign(Gtk.Align.CENTER)

        self.time_label = Gtk.Label(halign=Gtk.Align.END)
        self.time_label.add_css_class("row-time")

        self.badge = Gtk.Label(halign=Gtk.Align.END)
        self.badge.add_css_class("unread-badge")
        self.badge.set_visible(False)

        meta.append(self.time_label)
        meta.append(self.badge)

        box.append(self.avatar)
        box.append(text_box)
        box.append(meta)
        self.set_child(box)

    @property
    def conversation(self) -> Conversation | None:
        return self._conversation

    def bind(self, conversation: Conversation) -> None:
        if conversation is self._conversation:
            self._fill(conversation)
            return
        self.unbind()
        self._conversation = conversation
        for prop in (
            "title",
            "snippet",
            "timestamp",
            "unread",
            "account_color",
            "account_label",
            "account_index",
            "phone",
            "avatar",
        ):
            self._handlers.append(
                (conversation, conversation.connect(f"notify::{prop}", self._refresh))
            )
        self._fill(conversation)

    def unbind(self) -> None:
        for obj, handler_id in self._handlers:
            obj.disconnect(handler_id)
        self._handlers.clear()
        self._conversation = None

    def _refresh(self, *_args) -> None:
        if self._conversation is not None:
            self._fill(self._conversation)

    def _fill(self, conversation: Conversation) -> None:
        title = _single_line(conversation.title)
        if not title:
            title = _jid_user(conversation.chat_jid) or "Tanpa nama"

        self.avatar.set_name(title)
        self.avatar.set_color(conversation.account_color)
        self.avatar.set_picture(conversation.avatar)
        self.title_label.set_text(title)
        self.snippet_label.set_text(_single_line(conversation.snippet))
        self.time_label.set_text(format_time(conversation.timestamp))

        unread = conversation.unread
        self.badge.set_visible(unread > 0)
        if unread > 0:
            self.badge.set_text("99+" if unread > 99 else str(unread))
        if unread > 0:
            self.add_css_class("row-unread")
        else:
            self.remove_css_class("row-unread")


class ChatList(Gtk.Box):
    __gsignals__ = {
        "conversation-activated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # pengguna minta menghapus sebuah obrolan (dikonfirmasi oleh jendela)
        "delete-requested": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self, manager: AccountManager):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.manager = manager
        self._account_filter: str | None = None
        self._rows: dict[tuple[str, str], ChatRow] = {}
        self._active_key: tuple[str, str] | None = None
        self._suppress = False
        self._sync_id: int | None = None
        self.add_css_class("chat-sidebar")

        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self._list.set_activate_on_single_click(True)
        self._list.add_css_class("wa-chat-list")
        self._list.set_sort_func(self._sort_rows)
        self._list.connect("row-selected", self._on_row_selected)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self._list)
        self.append(scroller)

        manager.store.connect("items-changed", self._on_items_changed)
        # Susun daftar lewat idle: saat start maupun impor riwayat, store bisa
        # berubah berkali-kali dalam satu putaran; menunggu idle menggabungnya
        # jadi satu penyusunan ulang.
        self._schedule_sync()

    # -- filter -------------------------------------------------------------

    def set_account_filter(self, account_id: str | None) -> None:
        self._account_filter = account_id
        # Pemanggil membaca self._rows tepat setelah ini, jadi perlu sinkron.
        self._flush_sync()
        if self._active_key is not None and self._active_key not in self._rows:
            self._active_key = None
            self._suppress = True
            self._list.unselect_all()
            self._suppress = False
            self.emit("conversation-activated", None)

    def _match(self, conversation: Conversation | None) -> bool:
        if conversation is None:
            return False
        if self._account_filter is None:
            return True
        return conversation.account_id == self._account_filter

    def select(self, conversation: Conversation) -> bool:
        self._active_key = conversation.key
        # Percakapan baru mungkin baru saja disisipkan ke store; jalankan
        # penyusunan ulang yang tertunda supaya barisnya sudah ada saat dipilih.
        self._flush_sync()
        row = self._rows.get(conversation.key)
        if row is None:
            return False
        self._suppress = True
        self._list.select_row(row)
        self._suppress = False
        return True

    @property
    def active_key(self) -> tuple[str, str] | None:
        """Kunci percakapan yang sedang dianggap aktif oleh daftar ini.

        Dipakai jendela untuk membedakan seleksi kosong sementara (daftar
        menyusun ulang) dari penutupan obrolan yang memang disengaja.
        """
        return self._active_key

    # -- isi daftar ---------------------------------------------------------

    def _on_items_changed(self, _store, _position, _removed, _added) -> None:
        self._schedule_sync()

    def _schedule_sync(self) -> None:
        """Gabungkan perubahan store berturut-turut jadi satu ``_sync``.

        Impor riwayat menambah percakapan satu per satu, dan setiap
        penambahan memancarkan ``items-changed``. Menyusun ulang seluruh
        daftar pada tiap penambahan membuat impor jadi O(n^2) sehingga UI
        membeku. Idle menunda pekerjaan sampai main loop kembali idle sehingga
        semua perubahan dalam satu putaran hanya memicu satu penyusunan ulang.
        """
        if self._sync_id is None:
            self._sync_id = GLib.idle_add(self._run_sync)

    def _run_sync(self) -> bool:
        self._sync_id = None
        self._sync()
        return False

    def _cancel_pending_sync(self) -> None:
        if self._sync_id is not None:
            GLib.source_remove(self._sync_id)
            self._sync_id = None

    def _flush_sync(self) -> None:
        """Jalankan penyusunan ulang yang tertunda sekarang juga.

        Dipakai saat pemanggil butuh isi ``self._rows`` segera (mis. memilih
        baris percakapan yang baru dibuat).
        """
        self._cancel_pending_sync()
        self._sync()

    def _sync(self) -> None:
        # Seluruh penyusunan ulang dibungkus penekanan sinyal: saat baris
        # ditambah/dihapus/diurutkan, Gtk.ListBox bisa sesaat melepas seleksi
        # dan memancarkan row-selected kosong -- itu yang membuat obrolan
        # tertutup sendiri. Baris aktif dipulihkan di akhir.
        previous = self._suppress
        self._suppress = True
        try:
            store = self.manager.store
            wanted: dict[tuple[str, str], Conversation] = {}
            for index in range(store.get_n_items()):
                conversation = store.get_item(index)
                if self._match(conversation):
                    wanted[conversation.key] = conversation

            for key, row in list(self._rows.items()):
                if key not in wanted:
                    row.unbind()
                    self._list.remove(row)
                    del self._rows[key]

            for key, conversation in wanted.items():
                row = self._rows.get(key)
                if row is None:
                    row = ChatRow()
                    row.bind(conversation)
                    self._attach_menu(row)
                    self._rows[key] = row
                    self._list.append(row)
                elif row.conversation is not conversation:
                    row.bind(conversation)

            self._list.invalidate_sort()
            if self._active_key is not None:
                row = self._rows.get(self._active_key)
                if row is not None and self._list.get_selected_row() is not row:
                    self._list.select_row(row)
        finally:
            self._suppress = previous

    def _sort_rows(self, first: ChatRow, second: ChatRow) -> int:
        a = first.conversation
        b = second.conversation
        if a is None or b is None:
            return 0
        if a.timestamp != b.timestamp:
            return -1 if a.timestamp > b.timestamp else 1
        return -1 if a.title.lower() < b.title.lower() else (
            1 if a.title.lower() > b.title.lower() else 0
        )

    # -- menu klik kanan ----------------------------------------------------

    def _attach_menu(self, row: ChatRow) -> None:
        """Pasang menu klik kanan (hapus / tandai sudah dibaca) pada baris."""
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.connect("pressed", self._on_row_pressed)
        row.add_controller(gesture)

    def _on_row_pressed(self, gesture, _n_press, x, y) -> None:
        row = gesture.get_widget()
        conversation = getattr(row, "conversation", None)
        if conversation is None:
            return
        self._suppress = True
        self._list.select_row(row)
        self._suppress = False
        self._active_key = conversation.key
        self._show_row_menu(row, conversation, x, y)

    def _show_row_menu(
        self, row: ChatRow, conversation: Conversation, x: float, y: float
    ) -> None:
        popover = Gtk.Popover()
        popover.set_parent(row)
        popover.set_has_arrow(False)
        popover.set_position(Gtk.PositionType.BOTTOM)

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        read = Gtk.Button(label="Tandai sudah dibaca")
        read.add_css_class("flat")
        read.set_halign(Gtk.Align.FILL)
        read.connect(
            "clicked",
            lambda *_a: (self.manager.mark_conversation_read(conversation), popover.popdown()),
        )
        box.append(read)

        delete = Gtk.Button(label="Hapus obrolan\u2026")
        delete.add_css_class("flat")
        delete.set_halign(Gtk.Align.FILL)
        delete.connect(
            "clicked",
            lambda *_a: (self.emit("delete-requested", conversation), popover.popdown()),
        )
        box.append(delete)

        popover.set_child(box)
        popover.set_pointing_to(Gdk.Rectangle(int(x), int(y), 1, 1))
        popover.connect("closed", lambda pop: pop.unparent())
        popover.popup()

    # -- seleksi ------------------------------------------------------------

    def _on_row_selected(self, _list: Gtk.ListBox, row: ChatRow | None) -> None:
        # Seleksi kosong bisa terjadi sesaat saat daftar menyusun ulang baris.
        # Itu bukan permintaan menutup obrolan, jadi jangan diteruskan.
        if self._suppress or row is None:
            return
        conversation = row.conversation
        if conversation is None:
            return
        if self._active_key == conversation.key:
            return
        self._active_key = conversation.key
        self.emit("conversation-activated", conversation)
