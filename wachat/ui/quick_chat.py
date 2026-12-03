"""Dialog Quick Chat: pesan cepat dan balasan otomatis (khusus aplikasi ini).

Quick Chat bukan fitur WhatsApp. Ia punya dua bagian:

- **Pesan cepat**: kumpulan template yang bisa dipilih dari tombol di dekat
  lampiran, lalu isinya langsung terkirim.
- **Balasan otomatis**: balasan yang dikirim otomatis saat pesan baru masuk.
  Ada balasan bawaan untuk pengirim yang bukan kontak, dan aturan khusus per
  obrolan (dibuka dari menu tiga titik di tiap percakapan).

Isi aturannya disimpan lewat :mod:`wachat.quickchat` di ``settings.json``.
"""

from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, GLib, GObject, Gtk

from .. import quickchat
from ..account_manager import AccountManager


def _preview(text: str, limit: int = 80) -> str:
    """Ringkas teks menjadi satu baris pendek."""
    flat = " ".join((text or "").split())
    if len(flat) <= limit:
        return flat
    return flat[: limit - 1] + "\u2026"


def _build_header(
    title: str,
    subtitle: str,
    dialog: Adw.Dialog,
    save: Gtk.Button | None = None,
) -> Adw.HeaderBar:
    """Header dengan tombol tutup eksplisit (bentuk dialog di sini kustom).

    Sama seperti dialog kontak: tanpa tombol tutup bawaan, pengguna perlu cara
    jelas untuk membatalkan, jadi tombol \u2715 dipasang sendiri.
    """
    header = Adw.HeaderBar()
    header.set_show_end_title_buttons(False)
    header.set_title_widget(Adw.WindowTitle(title=title, subtitle=subtitle))
    close = Gtk.Button(icon_name="window-close-symbolic")
    close.add_css_class("flat")
    close.set_tooltip_text("Tutup")
    close.connect("clicked", lambda *_a: dialog.close())
    header.pack_end(close)
    if save is not None:
        header.pack_end(save)
    return header


class _BodyEditor(Gtk.Box):
    """Kotak teks multi-baris sederhana dengan label di atasnya."""

    def __init__(self, label_text: str, text: str = "", *, on_changed=None) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.set_margin_top(8)
        self.set_margin_bottom(8)
        self.set_margin_start(12)
        self.set_margin_end(12)

        if label_text:
            label = Gtk.Label(label=label_text, xalign=0)
            label.add_css_class("dim-label")
            label.add_css_class("caption")
            self.append(label)

        self._view = Gtk.TextView()
        self._view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._view.set_top_margin(6)
        self._view.set_bottom_margin(6)
        self._view.set_left_margin(6)
        self._view.set_right_margin(6)
        self._view.set_size_request(-1, 90)
        self._buffer = self._view.get_buffer()
        self._buffer.set_text(text or "")

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self._view)
        scroller.set_size_request(-1, 90)

        frame = Gtk.Frame()
        frame.set_child(scroller)
        self.append(frame)

        if on_changed is not None:
            self._buffer.connect("changed", lambda *_a: on_changed())

    def get_text(self) -> str:
        start, end = self._buffer.get_bounds()
        return self._buffer.get_text(start, end, False)


class QuickMessagePicker(Adw.Dialog):
    """Dialog kecil untuk memilih satu pesan cepat dan mengirimnya."""

    __gsignals__ = {
        "send-requested": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, manager: AccountManager):
        super().__init__()
        self.manager = manager
        self.set_title("Pesan cepat")
        self.set_content_width(400)
        self.set_content_height(500)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(
            _build_header("Pesan cepat", "Pilih untuk langsung mengirim", self)
        )

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        self._search = Gtk.SearchEntry()
        self._search.set_placeholder_text("Cari pesan cepat")
        self._search.connect("search-changed", lambda *_: self._reload())
        content.append(self._search)

        self._list = Gtk.ListBox()
        self._list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._list.add_css_class("boxed-list")
        self._list.connect("row-activated", self._on_row_activated)

        scroller = Gtk.ScrolledWindow(vexpand=True)
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroller.set_child(self._list)

        self._empty_page = Adw.StatusPage(
            title="Belum ada pesan cepat",
            description="Tambahkan template untuk memakainya dari kotak tulis.",
            icon_name="starred-symbolic",
        )
        add_button = Gtk.Button(label="Tambah pesan cepat")
        add_button.add_css_class("pill")
        add_button.add_css_class("suggested-action")
        add_button.set_halign(Gtk.Align.CENTER)
        add_button.connect("clicked", lambda *_: self._manage())
        self._empty_page.set_child(add_button)

        self._stack = Gtk.Stack(vexpand=True)
        self._stack.add_named(scroller, "list")
        self._stack.add_named(self._empty_page, "empty")
        content.append(self._stack)

        manage = Gtk.Button(label="Kelola Quick Chat\u2026")
        manage.add_css_class("flat")
        manage.connect("clicked", lambda *_: self._manage())
        content.append(manage)

        toolbar.set_content(content)
        self.set_child(toolbar)
        self._reload()

    def _reload(self) -> None:
        child = self._list.get_first_child()
        while child is not None:
            nxt = child.get_next_sibling()
            self._list.remove(child)
            child = nxt

        query = self._search.get_text().strip().lower()
        messages = self.manager.quick_chat.get("quick_messages", [])
        if query:
            messages = [
                item
                for item in messages
                if query
                in f"{item.get('title', '')} {item.get('body', '')}".lower()
            ]

        for item in messages:
            body = item.get("body", "")
            row = Adw.ActionRow()
            row.set_title(item.get("title") or _preview(body, 48))
            row.set_subtitle(_preview(body))
            row.set_activatable(True)
            row._quick_body = body  # type: ignore[attr-defined]
            row.add_suffix(Gtk.Image.new_from_icon_name("go-next-symbolic"))
            self._list.append(row)

        if messages:
            self._stack.set_visible_child_name("list")
        else:
            if query and self.manager.quick_chat.get("quick_messages"):
                self._empty_page.set_title("Tidak ada yang cocok")
                self._empty_page.set_description("Coba kata kunci lain.")
            else:
                self._empty_page.set_title("Belum ada pesan cepat")
                self._empty_page.set_description(
                    "Tambahkan template untuk memakainya dari kotak tulis."
                )
            self._stack.set_visible_child_name("empty")

    def _on_row_activated(self, _list, row: Adw.ActionRow) -> None:
        body = getattr(row, "_quick_body", "")
        if not body:
            return
        self.emit("send-requested", body)
        self.close()

    def _manage(self) -> None:
        dialog = QuickChatDialog(self.manager)
        dialog.connect("closed", lambda *_a: self._reload())
        dialog.present(self)


class _MessageEditor(Adw.Dialog):
    """Editor satu pesan cepat (judul opsional + isi wajib)."""

    def __init__(self, title_text: str, body_text: str, on_save) -> None:  # noqa: ANN001
        super().__init__()
        self._on_save = on_save
        self.set_title("Pesan cepat")
        self.set_content_width(440)
        self.set_content_height(460)

        save = Gtk.Button(label="Simpan")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._save())

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(
            _build_header("Pesan cepat", "Template untuk dikirim cepat", self, save=save)
        )

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_top(12)
        content.set_margin_bottom(12)
        content.set_margin_start(12)
        content.set_margin_end(12)

        title_group = Adw.PreferencesGroup()
        self._title_row = Adw.EntryRow(title="Judul (opsional)")
        self._title_row.set_text(title_text or "")
        title_group.add(self._title_row)
        content.append(title_group)

        self._body = _BodyEditor("Isi pesan", body_text or "")
        content.append(self._body)

        self._error = Gtk.Label(xalign=0)
        self._error.add_css_class("error")
        self._error.add_css_class("caption")
        self._error.set_visible(False)
        content.append(self._error)

        toolbar.set_content(content)
        self.set_child(toolbar)

    def _save(self) -> None:
        body = self._body.get_text().strip()
        if not body:
            self._error.set_text("Isi pesan tidak boleh kosong.")
            self._error.set_visible(True)
            return
        self._on_save(self._title_row.get_text().strip(), body)
        self.close()


class QuickChatDialog(Adw.Dialog):
    """Kelola pesan cepat dan balasan otomatis."""

    def __init__(self, manager: AccountManager):
        super().__init__()
        self.manager = manager
        self._message_rows: list[Gtk.Widget] = []
        self._rule_rows: list[Gtk.Widget] = []
        self._save_id: int | None = None

        self.set_title("Quick Chat")
        self.set_content_width(520)
        self.set_content_height(640)

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(
            _build_header("Quick Chat", "Pesan cepat & balasan otomatis", self)
        )

        page = Adw.PreferencesPage()
        page.add(self._build_auto_group())
        page.add(self._build_messages_group())
        page.add(self._build_rules_group())
        toolbar.set_content(page)
        self.set_child(toolbar)

    # -- balasan otomatis bawaan -------------------------------------------

    def _build_auto_group(self) -> Adw.PreferencesGroup:
        auto = self.manager.quick_chat["auto_reply"]
        group = Adw.PreferencesGroup(title="Balasan otomatis")
        group.set_description(
            "Dikirim saat pesan baru masuk dari pengirim yang bukan kontak."
        )

        self._auto_switch = Adw.SwitchRow(title="Aktifkan balasan otomatis")
        self._auto_switch.set_active(bool(auto.get("enabled")))
        self._auto_switch.connect("notify::active", lambda *_: self._apply_and_save())
        group.add(self._auto_switch)

        self._auto_text = _BodyEditor(
            "Isi balasan", auto.get("text", ""), on_changed=self._schedule_save
        )
        group.add(self._auto_text)

        self._cooldown = Adw.SpinRow.new_with_range(0, 86400, 30)
        self._cooldown.set_title("Jeda antar balasan")
        self._cooldown.set_subtitle("Detik; 0 berarti tanpa jeda.")
        self._cooldown.set_value(float(auto.get("cooldown") or 0))
        self._cooldown.connect("notify::value", lambda *_: self._apply_and_save())
        group.add(self._cooldown)
        return group

    # -- pesan cepat --------------------------------------------------------

    def _build_messages_group(self) -> Adw.PreferencesGroup:
        self._messages_group = Adw.PreferencesGroup(title="Pesan cepat")
        self._messages_group.set_description(
            "Muncul pada tombol di dekat lampiran kotak tulis."
        )
        self._populate_messages()
        return self._messages_group

    def _populate_messages(self) -> None:
        for row in self._message_rows:
            self._messages_group.remove(row)
        self._message_rows = []

        messages = self.manager.quick_chat.get("quick_messages", [])
        if not messages:
            hint = Adw.ActionRow(title="Belum ada pesan cepat")
            hint.set_subtitle("Tambahkan satu untuk memakainya dari kotak tulis.")
            self._messages_group.add(hint)
            self._message_rows.append(hint)

        for item in messages:
            body = item.get("body", "")
            row = Adw.ActionRow()
            row.set_title(item.get("title") or _preview(body, 48))
            row.set_subtitle(_preview(body))
            row.set_activatable(True)
            row.connect(
                "activated", lambda _r, mid=item["id"]: self._edit_message(mid)
            )
            delete = Gtk.Button(icon_name="user-trash-symbolic")
            delete.add_css_class("flat")
            delete.set_tooltip_text("Hapus")
            delete.set_valign(Gtk.Align.CENTER)
            delete.connect(
                "clicked", lambda _b, mid=item["id"]: self._delete_message(mid)
            )
            row.add_suffix(delete)
            self._messages_group.add(row)
            self._message_rows.append(row)

        add_row = Adw.ActionRow(title="Tambah pesan cepat\u2026")
        add_row.set_activatable(True)
        add = Gtk.Button(icon_name="list-add-symbolic")
        add.add_css_class("flat")
        add.set_tooltip_text("Tambah")
        add.set_valign(Gtk.Align.CENTER)
        add.connect("clicked", lambda *_: self._add_message())
        add_row.add_suffix(add)
        add_row.connect("activated", lambda *_: self._add_message())
        self._messages_group.add(add_row)
        self._message_rows.append(add_row)

    def _add_message(self) -> None:
        dialog = _MessageEditor("", "", self._save_message)
        dialog.present(self)

    def _edit_message(self, message_id: str) -> None:
        item = quickchat.find_message(self.manager.quick_chat, message_id)
        if item is None:
            return
        dialog = _MessageEditor(
            item.get("title", ""),
            item.get("body", ""),
            lambda title, body: self._save_message(title, body, message_id),
        )
        dialog.present(self)

    def _save_message(self, title: str, body: str, message_id: str = "") -> None:
        quickchat.upsert_message(
            self.manager.quick_chat, title=title, body=body, message_id=message_id
        )
        self.manager.save_quick_chat()
        self._populate_messages()

    def _delete_message(self, message_id: str) -> None:
        if quickchat.remove_message(self.manager.quick_chat, message_id):
            self.manager.save_quick_chat()
            self._populate_messages()

    # -- aturan khusus obrolan ---------------------------------------------

    def _build_rules_group(self) -> Adw.PreferencesGroup:
        self._rules_group = Adw.PreferencesGroup(title="Balasan khusus obrolan")
        self._rules_group.set_description(
            "Atur dari menu tiga titik di dalam sebuah obrolan."
        )
        self._populate_rules()
        return self._rules_group

    def _populate_rules(self) -> None:
        for row in self._rule_rows:
            self._rules_group.remove(row)
        self._rule_rows = []

        rules = self.manager.quick_chat["auto_reply"].get("rules", {})
        if not rules:
            hint = Adw.ActionRow(title="Belum ada aturan khusus")
            hint.set_subtitle("Buka obrolan lalu pilih \u201cBalasan otomatis\u2026\u201d.")
            self._rules_group.add(hint)
            self._rule_rows.append(hint)

        for key, rule in rules.items():
            account_id, jid = quickchat.parse_rule_key(key)
            title = self.manager.conversation_title(account_id, jid) or jid
            row = Adw.ActionRow(title=title)
            subtitle = _preview(rule.get("text", ""))
            if rule.get("once"):
                subtitle = f"{subtitle} \u00b7 kirim sekali"
            if not rule.get("enabled"):
                subtitle = f"{subtitle} \u00b7 nonaktif"
            row.set_subtitle(subtitle)
            delete = Gtk.Button(icon_name="user-trash-symbolic")
            delete.add_css_class("flat")
            delete.set_tooltip_text("Hapus aturan")
            delete.set_valign(Gtk.Align.CENTER)
            delete.connect("clicked", lambda _b, k=key: self._delete_rule(k))
            row.add_suffix(delete)
            self._rules_group.add(row)
            self._rule_rows.append(row)

    def _delete_rule(self, key: str) -> None:
        rules = self.manager.quick_chat["auto_reply"].get("rules", {})
        if rules.pop(key, None) is not None:
            self.manager.save_quick_chat()
            self._populate_rules()

    # -- penyimpanan --------------------------------------------------------

    def _collect_auto(self) -> None:
        auto = self.manager.quick_chat["auto_reply"]
        auto["enabled"] = self._auto_switch.get_active()
        auto["text"] = self._auto_text.get_text()
        auto["cooldown"] = int(self._cooldown.get_value())

    def _apply_and_save(self) -> None:
        self._collect_auto()
        self.manager.save_quick_chat()

    def _schedule_save(self) -> None:
        if self._save_id is not None:
            GLib.source_remove(self._save_id)
        self._save_id = GLib.timeout_add(600, self._flush_save)

    def _flush_save(self) -> bool:
        self._save_id = None
        self._apply_and_save()
        return False


class AutoReplyDialog(Adw.Dialog):
    """Atur balasan otomatis untuk satu obrolan."""

    def __init__(self, manager: AccountManager, conversation) -> None:  # noqa: ANN001
        super().__init__()
        self.manager = manager
        self.conversation = conversation
        self._rule_key = quickchat.rule_key(conversation.account_id, conversation.chat_jid)
        rules = manager.quick_chat["auto_reply"].get("rules", {})
        rule = rules.get(self._rule_key) or {}

        self.set_title("Balasan otomatis")
        self.set_content_width(460)
        self.set_content_height(520)

        save = Gtk.Button(label="Simpan")
        save.add_css_class("suggested-action")
        save.connect("clicked", lambda *_: self._on_save())

        toolbar = Adw.ToolbarView()
        toolbar.add_top_bar(
            _build_header(
                "Balasan otomatis",
                conversation.title or "",
                self,
                save=save,
            )
        )

        page = Adw.PreferencesPage()
        group = Adw.PreferencesGroup()
        group.set_description(
            "Balasan dikirim otomatis saat pesan baru masuk ke obrolan ini."
        )
        self._switch = Adw.SwitchRow(title="Aktifkan untuk obrolan ini")
        self._switch.set_active(bool(rule.get("enabled", True)) if rule else False)
        group.add(self._switch)

        self._once = Adw.SwitchRow(title="Kirim sekali saja")
        self._once.set_subtitle("Berhenti membalas setelah balasan pertama terkirim.")
        self._once.set_active(bool(rule.get("once")))
        group.add(self._once)

        self._body = _BodyEditor("Isi balasan", rule.get("text", ""))
        group.add(self._body)

        page.add(group)
        toolbar.set_content(page)
        self.set_child(toolbar)

    def _on_save(self) -> None:
        auto = self.manager.quick_chat["auto_reply"]
        rules = auto.setdefault("rules", {})
        text = self._body.get_text().strip()
        if not text:
            # Isi kosong berarti aturan dihapus (normalize juga membuangnya).
            rules.pop(self._rule_key, None)
        else:
            existing = rules.get(self._rule_key) or {}
            rules[self._rule_key] = {
                "enabled": self._switch.get_active(),
                "text": text,
                "once": self._once.get_active(),
                "last_reply": existing.get("last_reply", 0),
            }
        self.manager.save_quick_chat()
        self.close()


__all__ = [
    "AutoReplyDialog",
    "QuickChatDialog",
    "QuickMessagePicker",
]
