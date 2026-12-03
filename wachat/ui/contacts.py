"""Dialog kontak dan obrolan baru.

Daftar kontak dimuat di latar belakang lewat ``AccountManager`` lalu
ditampilkan dengan ``Gtk.ListView`` yang didukung model *malas* (lazy).
Model hanya menyimpan baris mentah dan indeks yang lolos filter; objek baris
baru dibuat ketika ``Gtk.ListView`` benar-benar merendernya. Jadi membuka
dialog tidak lagi bergantung pada jumlah kontak: sepuluh ribu atau seratus
ribu kontak sama-sama instan karena awalnya hanya belasan baris yang tampil,
dan sisanya dibuat begitu digulir.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gio, GLib, GObject, Gtk, Pango

from ..account_manager import AccountManager
from .avatar import AvatarBadge


class _ContactItem(GObject.Object):
    __gtype_name__ = "WachatContactItem"

    # Nilai disimpan sebagai atribut Python biasa, bukan GObject.Property.
    # Gio.ListStore hanya butuh item berupa GObject; factory membaca atribut
    # langsung. Menetapkan lewat mesin property GObject ~6x lebih lambat.
    def __init__(self, row: dict):
        super().__init__()
        self.account_id = row["account_id"]
        self.account_label = row["account_label"]
        self.account_color = row["account_color"]
        self.jid = row["jid"]
        self.name = row["name"]
        self.phone = row["phone"]


class _ContactListModel(GObject.Object, Gio.ListModel):
    """Model malas + filter untuk daftar kontak.

    Menyimpan daftar baris (dict) dan daftar indeks yang lolos filter. Objek
    :class:`_ContactItem` dibuat di ``do_get_item`` dan di-cache per indeks
    baris, sehingga baris yang tidak terlihat tidak pernah dibuat. Filter
    dijalankan di atas string ``haystack`` yang sudah dihitung sekali, jadi
    mengetik pencarian tetap ringan walau kontaknya puluhan ribu.
    """

    __gtype_name__ = "WachatContactListModel"

    def __init__(self) -> None:
        super().__init__()
        self._rows: list[dict] = []
        self._haystacks: list[str] | None = None
        self._visible: list[int] = []
        self._cache: dict[int, _ContactItem] = {}
        self._query = ""
        self._account_filter: str | None = None
        self._reported = 0

    # -- Gio.ListModel ------------------------------------------------------

    def do_get_item_type(self):  # noqa: ANN201 - dipanggil mesin GObject
        return _ContactItem

    def do_get_n_items(self) -> int:
        return len(self._visible)

    def do_get_item(self, position: int):  # noqa: ANN201
        if position < 0 or position >= len(self._visible):
            return None
        index = self._visible[position]
        item = self._cache.get(index)
        if item is None:
            item = _ContactItem(self._rows[index])
            self._cache[index] = item
        return item

    # -- API ----------------------------------------------------------------

    @property
    def total(self) -> int:
        return len(self._rows)

    def set_rows(self, rows: list[dict]) -> None:
        # Pemanggil selalu menyerahkan list baru (hasil pemuatan), jadi tidak
        # perlu menyalin lagi.
        self._rows = rows
        # Haystack untuk pencarian dibangun malas: saat dialog dibuka tanpa
        # kata kunci, kita tidak perlu menyentuh ribuan string sama sekali.
        self._haystacks = None
        self._cache.clear()
        self._apply_filter()

    def set_filter(self, query: str, account_filter: str | None) -> None:
        if query == self._query and account_filter == self._account_filter:
            return
        self._query = query
        self._account_filter = account_filter
        self._apply_filter()

    def _apply_filter(self) -> None:
        query = self._query
        account_filter = self._account_filter
        if not query and account_filter is None:
            visible = list(range(len(self._rows)))
        else:
            if query and self._haystacks is None:
                self._haystacks = [
                    f"{row['name']} {row['phone']} {row['account_label']}".lower()
                    for row in self._rows
                ]
            haystacks = self._haystacks or []
            visible = []
            rows = self._rows
            for index in range(len(rows)):
                if (
                    account_filter is not None
                    and rows[index]["account_id"] != account_filter
                ):
                    continue
                if query and query not in haystacks[index]:
                    continue
                visible.append(index)
        self._visible = visible
        old = self._reported
        new = len(visible)
        self._reported = new
        if old or new:
            self.emit("items-changed", 0, old, new)


class ContactPicker(Gtk.Box):
    """Pemilih kontak dengan filter akun dan pencarian instan."""

    __gsignals__ = {
        "contact-selected": (GObject.SignalFlags.RUN_FIRST, None, (str, str, str)),
    }

    def __init__(self, manager: AccountManager):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        self.manager = manager
        self._account_ids: list[str | None] = [None]
        self._query = ""
        self._account_filter: str | None = None
        self._loading_contacts = False
        self._status_id: int | None = None
        # id idle untuk menerapkan baris kontak secara tertunda.
        self._rows_pending_id: int | None = None
        self._disposed = False

        self.set_margin_top(12)
        self.set_margin_bottom(12)
        self.set_margin_start(14)
        self.set_margin_end(14)

        labels = ["Semua akun"]
        for account in manager.accounts.values():
            labels.append(account.label)
            self._account_ids.append(account.id)
        self._account_dropdown = Gtk.DropDown.new_from_strings(labels)
        self._account_dropdown.set_tooltip_text("Filter akun")
        self._account_dropdown.connect("notify::selected", self._on_filter_changed)
        self.append(self._account_dropdown)

        self._search = Gtk.SearchEntry()
        self._search.set_placeholder_text("Cari nama atau nomor")
        self._search.set_hexpand(True)
        self._search.connect("search-changed", self._on_search_changed)
        self.append(self._search)

        self._model = _ContactListModel()
        self._selection = Gtk.SingleSelection(model=self._model)
        self._selection.set_autoselect(False)
        self._selection.set_can_unselect(True)

        factory = Gtk.SignalListItemFactory()
        factory.connect("setup", self._setup_row)
        factory.connect("bind", self._bind_row)

        self._view = Gtk.ListView(model=self._selection, factory=factory)
        self._view.set_single_click_activate(True)
        self._view.connect("activate", self._on_row_activated)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self._view)

        self._loading_page = Adw.StatusPage(
            title="Memuat kontak\u2026",
            description="Membaca buku telepon akun WhatsApp.",
        )
        spinner = Gtk.Spinner()
        spinner.set_size_request(32, 32)
        spinner.start()
        self._loading_page.set_child(spinner)

        self._empty_page = Adw.StatusPage(
            title="Tidak ada kontak",
            description="Kontak akan muncul setelah akun selesai tersinkron.",
            icon_name="system-users-symbolic",
        )

        self._stack = Gtk.Stack(vexpand=True, hexpand=True)
        self._stack.add_named(scroller, "list")
        self._stack.add_named(self._loading_page, "loading")
        self._stack.add_named(self._empty_page, "empty")
        self.append(self._stack)

        self.connect("notify::root", self._on_root_changed)
        self._load_contacts()

    def _on_root_changed(self, *_args) -> None:
        if self.get_root() is None:
            self._on_unroot(self)

    def _on_unroot(self, _widget) -> None:
        """Hentikan pekerjaan UI yang tertunda saat dialog ditutup."""
        self._disposed = True
        if self._status_id is not None:
            GLib.source_remove(self._status_id)
            self._status_id = None
        if self._rows_pending_id is not None:
            GLib.source_remove(self._rows_pending_id)
            self._rows_pending_id = None

    # -- pemuatan -----------------------------------------------------------

    def _load_contacts(self) -> None:
        if not self.manager.accounts:
            self._loading_contacts = False
            self._update_status()
            return
        # Selalu lewat load_contacts_async: bila cache tersedia ia menjawab
        # seketika (data mungkin usang) sambil menyegarkan di latar belakang,
        # dan bila belum ada ia memanggil callback setelah worker selesai.
        self._loading_contacts = True
        self._update_status()
        self.manager.load_contacts_async(self._on_contacts_loaded)

    def _on_contacts_loaded(self, rows: list[dict]) -> None:
        if self._disposed:
            return
        self._loading_contacts = False
        # Terapkan baris lewat idle: saat cache sudah hangat, callback ini
        # dipanggil seketika di dalam __init__/present sehingga mengisi model di
        # sini akan menahan penggambaran dialog. Menundanya satu putaran idle
        # membuat dialog muncul mulus lebih dulu, lalu daftar terisi.
        if self._rows_pending_id is not None:
            GLib.source_remove(self._rows_pending_id)
        self._rows_pending_id = GLib.idle_add(self._apply_rows, rows)

    def _apply_rows(self, rows: list[dict]) -> bool:
        self._rows_pending_id = None
        if self._disposed:
            return False
        self._model.set_rows(rows)
        self._queue_status()
        return False

    # -- filter -------------------------------------------------------------

    def _on_filter_changed(self, dropdown: Gtk.DropDown, _pspec) -> None:
        index = dropdown.get_selected()
        if 0 <= index < len(self._account_ids):
            self._account_filter = self._account_ids[index]
            self._model.set_filter(self._query, self._account_filter)
            self._queue_status()

    def _on_search_changed(self, entry: Gtk.SearchEntry) -> None:
        self._query = entry.get_text().strip().lower()
        self._model.set_filter(self._query, self._account_filter)
        self._queue_status()

    # -- baris --------------------------------------------------------------

    def _setup_row(self, _factory, list_item: Gtk.ListItem) -> None:
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        row.add_css_class("contact-row")
        row.set_hexpand(True)

        badge = AvatarBadge(size=34)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.set_hexpand(True)

        title = Gtk.Label(xalign=0)
        title.set_ellipsize(Pango.EllipsizeMode.END)
        title.add_css_class("row-title")

        subtitle = Gtk.Label(xalign=0)
        subtitle.set_ellipsize(Pango.EllipsizeMode.END)
        subtitle.add_css_class("row-snippet")

        text.append(title)
        text.append(subtitle)
        row.append(badge)
        row.append(text)

        row.avatar = badge  # type: ignore[attr-defined]
        row.title = title  # type: ignore[attr-defined]
        row.subtitle = subtitle  # type: ignore[attr-defined]
        list_item.set_child(row)

    def _bind_row(self, _factory, list_item: Gtk.ListItem) -> None:
        item = list_item.get_item()
        row = list_item.get_child()
        if item is None or row is None:
            return
        row.avatar.set_name(item.name)  # type: ignore[attr-defined]
        row.avatar.set_color(item.account_color)  # type: ignore[attr-defined]
        row.title.set_text(item.name)  # type: ignore[attr-defined]
        row.subtitle.set_text(  # type: ignore[attr-defined]
            f"{item.phone} \u00b7 {item.account_label}"
        )
        row.set_tooltip_text(f"{item.name}\n{item.phone} \u00b7 {item.account_label}")

    def _on_row_activated(self, _view: Gtk.ListView, position: int) -> None:
        item = self._selection.get_item(position)
        if item is None:
            return
        self.emit("contact-selected", item.account_id, item.jid, item.name)

    # -- status -------------------------------------------------------------

    def _queue_status(self) -> None:
        if self._disposed:
            return
        if self._status_id is None:
            self._status_id = GLib.idle_add(self._update_status)

    def _update_status(self) -> bool:
        self._status_id = None
        total = self._model.total
        visible = self._model.get_n_items()
        if self._loading_contacts:
            self._stack.set_visible_child_name("loading")
            return False
        if total == 0:
            self._empty_page.set_title("Tidak ada kontak")
            self._empty_page.set_description(
                "Kontak akan muncul setelah akun selesai tersinkron."
            )
            self._stack.set_visible_child_name("empty")
            return False
        if visible == 0:
            self._empty_page.set_title("Tidak ada kontak yang cocok")
            self._empty_page.set_description(
                "Coba nama, nomor, atau filter akun yang lain."
            )
            self._stack.set_visible_child_name("empty")
            return False
        self._stack.set_visible_child_name("list")
        return False


class ContactDialog(Adw.Dialog):
    """Dialog berisi pemilih kontak; dipakai untuk Kontak dan Obrolan Baru."""

    __gsignals__ = {
        "contact-selected": (GObject.SignalFlags.RUN_FIRST, None, (str, str, str)),
    }

    def __init__(
        self,
        manager: AccountManager,
        *,
        title: str = "Kontak",
        subtitle: str = "Semua kontak dari akun yang terhubung",
    ):
        super().__init__()
        self.manager = manager
        self.set_title(title)
        self.set_content_width(480)
        self.set_content_height(620)

        toolbar = Adw.ToolbarView()
        header = Adw.HeaderBar()
        header.set_show_end_title_buttons(False)
        header.set_title_widget(Adw.WindowTitle(title=title, subtitle=subtitle))

        # Tombol tutup eksplisit: bentuk dialog di sini memakai ToolbarView
        # sendiri, sehingga libadwaita tidak menambahkan tombol tutup bawaan.
        # Pengguna butuh cara jelas untuk membatalkan tanpa memilih kontak.
        close_button = Gtk.Button(icon_name="window-close-symbolic")
        close_button.add_css_class("flat")
        close_button.set_tooltip_text("Tutup")
        close_button.connect("clicked", lambda *_a: self.close())
        header.pack_end(close_button)
        toolbar.add_top_bar(header)

        self._picker = ContactPicker(manager)
        self._picker.connect("contact-selected", self._on_contact_selected)
        toolbar.set_content(self._picker)
        self.set_child(toolbar)

    def _on_contact_selected(self, _picker, account_id: str, jid: str, title: str) -> None:
        self.emit("contact-selected", account_id, jid, title)
        self.close()


__all__ = ["ContactDialog", "ContactPicker"]