"""Tampilan percakapan: header, gelembung pesan, dan kotak tulis."""

from __future__ import annotations

import time
from dataclasses import dataclass

import gi

gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")

from gi.repository import Adw, Gdk, Gio, GLib, GObject, Gtk, Pango

from .. import media as media_lib
from ..models import Conversation, Message
from .avatar import AvatarBadge
from .format import format_phone

STATUS_TEXT = {
    "pending": "mengirim\u2026",
    "failed": "gagal terkirim",
    "sent": "",
}

# Cache tekstur agar membuka ulang chat tidak memuat berkas yang sama terus.
_TEXTURES: dict[str, tuple[float, Gdk.Texture]] = {}
_TEXTURE_LIMIT = 160


def _texture_for(path: str) -> Gdk.Texture | None:
    if not path:
        return None
    try:
        stamp = time.time()
        cached = _TEXTURES.get(path)
        if cached is not None:
            return cached[1]
        texture = Gdk.Texture.new_from_filename(path)
        if len(_TEXTURES) >= _TEXTURE_LIMIT:
            _TEXTURES.pop(next(iter(_TEXTURES)), None)
        _TEXTURES[path] = (stamp, texture)
        return texture
    except Exception:  # noqa: BLE001 - berkas bisa hilang/format aneh
        return None


def _texture_from_bytes(data: bytes | None) -> Gdk.Texture | None:
    if not data:
        return None
    try:
        return Gdk.Texture.new_from_bytes(GLib.Bytes.new(bytes(data)))
    except Exception:  # noqa: BLE001
        return None


def _duration(seconds: int) -> str:
    seconds = max(0, int(seconds or 0))
    return f"{seconds // 60}:{seconds % 60:02d}"


@dataclass
class _Bubble:
    message: Message
    status: Gtk.Label | None
    content: Gtk.Box
    row: Gtk.Widget


class ChatView(Gtk.Box):
    __gsignals__ = {
        "send-requested": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
        # (path, caption)
        "media-requested": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
        "add-account-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # opsi obrolan yang sedang terbuka
        "delete-requested": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "mark-read-requested": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # pesan cepat diminta dari tombol di dekat lampiran
        "quick-chat-requested": (GObject.SignalFlags.RUN_FIRST, None, ()),
        # atur balasan otomatis untuk obrolan yang sedang terbuka
        "auto-reply-requested": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
    }

    def __init__(self):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self._conversation: Conversation | None = None
        self._bubbles: list[_Bubble] = []
        self._has_accounts: bool | None = None
        self._file_dialog: Gtk.FileDialog | None = None

        self._stack = Gtk.Stack(hexpand=True, vexpand=True)
        self._stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self._stack.add_named(self._build_placeholder(), "empty")
        self._stack.add_named(self._build_chat_page(), "chat")
        self._stack.set_visible_child_name("empty")
        self.append(self._stack)

    # -- pembangunan UI -----------------------------------------------------

    def _build_placeholder(self) -> Gtk.Widget:
        page = Adw.StatusPage()
        page.set_icon_name("system-users-symbolic")
        self._placeholder_page = page
        page.set_title("Pilih percakapan")
        page.set_description(
            "Semua akun digabung dalam satu daftar. Balasan otomatis\n"
            "dikirim lewat akun pemilik percakapan."
        )
        self._add_account_button = Gtk.Button(label="Tambah akun WhatsApp")
        self._add_account_button.add_css_class("suggested-action")
        self._add_account_button.add_css_class("pill")
        self._add_account_button.set_halign(Gtk.Align.CENTER)
        self._add_account_button.set_visible(False)
        self._add_account_button.connect(
            "clicked", lambda *_: self.emit("add-account-requested")
        )
        page.set_child(self._add_account_button)
        return page

    def set_has_accounts(self, has_accounts: bool) -> None:
        """Tampilkan ajakan menambah akun saat belum ada akun sama sekali."""
        if has_accounts == self._has_accounts:
            return
        self._has_accounts = has_accounts
        if has_accounts:
            self._placeholder_page.set_title("Pilih percakapan")
            self._placeholder_page.set_description(
                "Semua akun digabung dalam satu daftar. Balasan otomatis\n"
                "dikirim lewat akun pemilik percakapan."
            )
            self._add_account_button.set_visible(False)
        else:
            self._placeholder_page.set_title("Belum ada akun WhatsApp")
            self._placeholder_page.set_description(
                "Tambahkan nomor untuk mulai menerima pesan sungguhan.\n"
                "Percakapan akan muncul di sini secara langsung."
            )
            self._add_account_button.set_visible(True)

    def _build_chat_page(self) -> Gtk.Widget:
        page = Gtk.Box(orientation=Gtk.Orientation.VERTICAL)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        header.add_css_class("chat-header")
        self._header_avatar = AvatarBadge(size=36)
        header.append(self._header_avatar)

        header_text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        self._header_title = Gtk.Label(xalign=0)
        self._header_title.set_ellipsize(Pango.EllipsizeMode.END)
        self._header_title.add_css_class("chat-title")
        self._header_subtitle = Gtk.Label(xalign=0)
        self._header_subtitle.add_css_class("row-snippet")
        header_text.append(self._header_title)
        header_text.append(self._header_subtitle)
        header.append(header_text)

        self._chat_menu_button = Gtk.MenuButton()
        self._chat_menu_button.set_icon_name("view-more-symbolic")
        self._chat_menu_button.set_tooltip_text("Opsi obrolan")
        self._chat_menu_button.add_css_class("flat")
        self._chat_menu_button.set_valign(Gtk.Align.CENTER)
        self._chat_menu_button.set_popover(self._build_chat_menu())
        header.append(self._chat_menu_button)
        page.append(header)

        self._scroller = Gtk.ScrolledWindow(vexpand=True)
        self._scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self._messages = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        self._messages.set_margin_top(10)
        self._messages.set_margin_bottom(10)
        self._scroller.set_child(self._messages)
        page.append(self._scroller)

        composer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        composer.add_css_class("composer")
        self._attach_button = Gtk.Button(icon_name="mail-attachment-symbolic")
        self._attach_button.set_tooltip_text(
            "Lampirkan foto atau berkas \u00b7 Ctrl+V untuk tempel gambar"
        )
        self._attach_button.connect("clicked", self._on_attach)
        self._quick_button = Gtk.Button(icon_name="starred-symbolic")
        self._quick_button.set_tooltip_text("Pesan cepat")
        self._quick_button.connect("clicked", self._on_quick_chat)
        self._entry = Gtk.Entry(hexpand=True)
        self._entry.set_placeholder_text("Tulis pesan\u2026")
        self._entry.connect("activate", self._on_send)
        paste = Gtk.EventControllerKey()
        paste.set_propagation_phase(Gtk.PropagationPhase.CAPTURE)
        paste.connect("key-pressed", self._on_key_pressed)
        self._entry.add_controller(paste)
        self._send_button = Gtk.Button(icon_name="mail-send-symbolic")
        self._send_button.add_css_class("suggested-action")
        self._send_button.set_tooltip_text("Kirim")
        self._send_button.connect("clicked", self._on_send)
        composer.append(self._attach_button)
        composer.append(self._quick_button)
        composer.append(self._entry)
        composer.append(self._send_button)
        page.append(composer)

        return page

    # -- API untuk window ---------------------------------------------------

    def _build_chat_menu(self) -> Gtk.Popover:
        """Popup opsi untuk obrolan yang sedang dibuka."""
        popover = Gtk.Popover()
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        box.set_margin_top(6)
        box.set_margin_bottom(6)
        box.set_margin_start(6)
        box.set_margin_end(6)

        read = Gtk.Button(label="Tandai sudah dibaca")
        read.add_css_class("flat")
        read.connect("clicked", self._on_mark_read)
        auto_reply = Gtk.Button(label="Balasan otomatis…")
        auto_reply.add_css_class("flat")
        auto_reply.connect("clicked", self._on_auto_reply)
        delete = Gtk.Button(label="Hapus obrolan…")
        delete.add_css_class("flat")
        delete.connect("clicked", self._on_delete)
        box.append(read)
        box.append(auto_reply)
        box.append(delete)
        popover.set_child(box)
        return popover

    def _on_auto_reply(self, _button) -> None:
        if self._conversation is not None:
            self.emit("auto-reply-requested", self._conversation)
        self._chat_menu_button.popdown()

    def _on_mark_read(self, _button) -> None:
        if self._conversation is not None:
            self.emit("mark-read-requested", self._conversation)
        self._chat_menu_button.popdown()

    def _on_delete(self, _button) -> None:
        if self._conversation is not None:
            self.emit("delete-requested", self._conversation)
        self._chat_menu_button.popdown()

    def show_conversation(self, conversation: Conversation, messages: list[Message]) -> None:
        self._conversation = conversation
        self.update_header(conversation)

        child = self._messages.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            self._messages.remove(child)
            child = next_child
        self._bubbles.clear()

        for message in messages:
            self._add_bubble(conversation, message)

        self._stack.set_visible_child_name("chat")
        self._scroll_to_bottom()
        self._entry.grab_focus()

    def update_header(self, conversation: Conversation) -> None:
        """Perbarui header saja tanpa menyentuh daftar pesan."""
        self._header_avatar.set_name(conversation.title)
        self._header_avatar.set_color(conversation.account_color)
        self._header_avatar.set_picture(conversation.avatar)
        self._header_title.set_text(conversation.title)
        if conversation.is_group:
            subtitle = "Grup" if not conversation.phone else f"Grup \u00b7 {format_phone(conversation.phone)}"
        else:
            subtitle = format_phone(conversation.phone) or "Kontak WhatsApp"
        self._header_subtitle.set_text(subtitle)

    def clear(self) -> None:
        self._conversation = None
        self._stack.set_visible_child_name("empty")

    def append_message(self, conversation: Conversation, message: Message) -> None:
        if self._conversation is None or self._conversation.key != conversation.key:
            return
        self._add_bubble(conversation, message)
        self._scroll_to_bottom()

    def update_message(self, message: Message) -> None:
        for bubble in self._bubbles:
            if bubble.message is message or bubble.message.msg_id == message.msg_id:
                self._copy_message(bubble.message, message)
                self._fill_content(bubble.content, bubble.message)
                self._update_status(bubble.status, bubble.message)
                return

    def update_media(
        self, account_id: str, chat_jid: str, msg_id: str, info
    ) -> None:
        """Isi media selesai diunduh: perbarui gelembung yang sudah tampil."""
        if (
            self._conversation is None
            or self._conversation.account_id != account_id
            or self._conversation.chat_jid != chat_jid
        ):
            return
        for bubble in self._bubbles:
            if bubble.message.msg_id != msg_id:
                continue
            message = bubble.message
            message.media_path = getattr(info, "path", "") or message.media_path
            message.media_thumb = getattr(info, "thumb", "") or message.media_thumb
            message.media_mime = getattr(info, "mime", "") or message.media_mime
            message.media_name = getattr(info, "name", "") or message.media_name
            message.media_size = getattr(info, "size", 0) or message.media_size
            message.media_seconds = getattr(info, "seconds", 0) or message.media_seconds
            self._fill_content(bubble.content, message)
            return

    # -- gelembung ----------------------------------------------------------

    @staticmethod
    def _copy_message(target: Message, source: Message) -> None:
        target.text = source.text
        target.status = source.status
        target.media_type = source.media_type
        target.media_path = source.media_path
        target.media_thumb = source.media_thumb
        target.media_mime = source.media_mime
        target.media_name = source.media_name
        target.media_size = source.media_size
        target.media_seconds = source.media_seconds
        target.media_thumb_data = source.media_thumb_data

    def _add_bubble(self, conversation: Conversation, message: Message) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        outer.set_margin_top(2)
        outer.set_margin_bottom(2)
        outer.set_margin_start(14)
        outer.set_margin_end(14)
        outer.set_halign(Gtk.Align.END if message.from_me else Gtk.Align.START)

        column = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)

        if conversation.is_group and not message.from_me:
            sender = Gtk.Label(label=message.sender_name, xalign=0)
            sender.add_css_class("bubble-sender")
            column.append(sender)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
        content.add_css_class("bubble-out" if message.from_me else "bubble-in")
        if message.media_type:
            content.add_css_class("bubble-media")
        content.set_halign(Gtk.Align.END if message.from_me else Gtk.Align.START)
        self._fill_content(content, message)
        column.append(content)

        status_label: Gtk.Label | None = None
        if message.from_me:
            status_label = Gtk.Label(xalign=1)
            status_label.add_css_class("bubble-status")
            column.append(status_label)
            self._update_status(status_label, message)

        outer.append(column)
        self._messages.append(outer)
        self._bubbles.append(_Bubble(message, status_label, content, outer))

    def _fill_content(self, content: Gtk.Box, message: Message) -> None:
        child = content.get_first_child()
        while child is not None:
            next_child = child.get_next_sibling()
            content.remove(child)
            child = next_child

        if message.media_type:
            widget = self._media_widget(message)
            if widget is not None:
                content.append(widget)

        if message.text:
            label = Gtk.Label(label=message.text, xalign=0)
            label.set_wrap(True)
            label.set_selectable(True)
            label.add_css_class("bubble-text")
            content.append(label)

        if not message.media_type and not message.text:
            label = Gtk.Label(label="\u2026", xalign=0)
            label.add_css_class("bubble-text")
            content.append(label)

    def _media_widget(self, message: Message) -> Gtk.Widget | None:
        kind = message.media_type
        if kind in {"image", "sticker"}:
            return self._image_widget(message, kind == "sticker")
        if kind == "video":
            return self._video_widget(message)
        if kind == "audio":
            return self._audio_widget(message)
        if kind == "document":
            return self._document_widget(message)
        if kind == "location":
            return self._location_widget(message)
        if kind == "contact":
            return self._simple_media_widget(
                "avatar-default-symbolic", message.media_name or message.text or "Kontak"
            )
        if kind == "revoked":
            return self._simple_media_widget("action-unavailable-symbolic", "Pesan dihapus")
        return None

    def _picture(self, message: Message, max_side: int = 280) -> Gtk.Widget | None:
        texture = _texture_for(message.media_thumb or message.media_path)
        if texture is None:
            texture = _texture_from_bytes(message.media_thumb_data)
        if texture is None:
            return None
        picture = Gtk.Picture.new_for_paintable(texture)
        picture.set_can_shrink(True)
        picture.set_content_fit(Gtk.ContentFit.CONTAIN)
        # Batasi sisi terpanjang agar foto besar tidak meluber dari gelembung.
        width, height = texture.get_width(), texture.get_height()
        if width > 0 and height > 0:
            scale = min(1.0, max_side / max(width, height))
            picture.set_size_request(
                max(1, round(width * scale)), max(1, round(height * scale))
            )
        if message.media_path:
            gesture = Gtk.GestureClick()
            gesture.set_button(1)
            gesture.connect(
                "released", lambda *_: self._open_path(message.media_path)
            )
            picture.add_controller(gesture)
            picture.set_tooltip_text("Klik untuk membuka \u00b7 klik kanan untuk menyalin")
        self._add_picture_menu(picture, message, texture)
        return picture

    def _add_picture_menu(
        self, picture: Gtk.Widget, message: Message, texture: Gdk.Texture
    ) -> None:
        """Klik kanan gambar: salin ke papan klip, atau buka berkasnya."""
        gesture = Gtk.GestureClick()
        gesture.set_button(3)
        gesture.connect(
            "pressed",
            lambda *_: self._show_picture_menu(picture, message, texture),
        )
        picture.add_controller(gesture)

    def _show_picture_menu(
        self, picture: Gtk.Widget, message: Message, texture: Gdk.Texture
    ) -> None:
        popover = Gtk.PopoverMenu()
        popover.set_has_arrow(False)
        popover.set_parent(picture)

        actions = Gio.SimpleActionGroup()

        def copy_image(*_args) -> None:
            # Pakai berkas resolusi penuh bila ada, bukan thumbnail gelembung.
            best = _texture_for(message.media_path) if message.media_path else None
            chosen = best or texture
            clipboard = self.get_clipboard()
            # Sebagian typelib GTK tidak mengekspor set_texture(); pakai
            # set_content + ContentProvider sebagai jalur cadangan.
            setter = getattr(clipboard, "set_texture", None)
            if setter is not None:
                setter(chosen)
            else:
                clipboard.set_content(Gdk.ContentProvider.new_for_value(chosen))

        copy_action = Gio.SimpleAction.new("copy-image", None)
        copy_action.connect("activate", copy_image)
        actions.add_action(copy_action)

        menu = Gio.Menu()
        menu.append("Salin gambar", "picture.copy-image")
        if message.media_path:
            open_action = Gio.SimpleAction.new("open", None)
            open_action.connect(
                "activate", lambda *_: self._open_path(message.media_path)
            )
            actions.add_action(open_action)
            menu.append("Buka", "picture.open")

        popover.set_menu_model(menu)
        picture.insert_action_group("picture", actions)
        popover.connect("closed", lambda p: p.unparent())
        popover.popup()

    def _image_widget(self, message: Message, sticker: bool) -> Gtk.Widget:
        picture = self._picture(message, max_side=140 if sticker else 280)
        if picture is not None:
            return picture
        return self._placeholder_media(
            "image-x-generic-symbolic",
            "Stiker" if sticker else "Foto",
            "Mengunduh\u2026" if message.media_path else "Media tidak tersedia",
        )

    def _video_widget(self, message: Message) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        picture = self._picture(message)
        if picture is not None:
            overlay = Gtk.Overlay()
            overlay.set_child(picture)
            icon = Gtk.Image.new_from_icon_name("media-playback-start-symbolic")
            icon.set_pixel_size(42)
            icon.set_halign(Gtk.Align.CENTER)
            icon.set_valign(Gtk.Align.CENTER)
            icon.add_css_class("media-play")
            overlay.add_overlay(icon)
            box.append(overlay)
        else:
            box.append(
                self._placeholder_media(
                    "video-x-generic-symbolic",
                    "Video",
                    "Media tidak tersedia",
                )
            )
        meta = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        meta.append(Gtk.Image.new_from_icon_name("video-x-generic-symbolic"))
        label = Gtk.Label(
            label=f"Video \u00b7 {_duration(message.media_seconds)}", xalign=0
        )
        label.add_css_class("media-meta")
        meta.append(label)
        if message.media_path:
            meta.append(self._open_button(message.media_path))
        box.append(meta)
        return box

    def _audio_widget(self, message: Message) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        icon = Gtk.Image.new_from_icon_name("audio-x-generic-symbolic")
        icon.set_pixel_size(24)
        box.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        title = Gtk.Label(label=message.media_name or "Pesan suara", xalign=0)
        title.add_css_class("media-meta")
        subtitle = Gtk.Label(
            label=_duration(message.media_seconds) or "Audio", xalign=0
        )
        subtitle.add_css_class("media-sub")
        text.append(title)
        text.append(subtitle)
        box.append(text)
        if message.media_path:
            box.append(self._open_button(message.media_path))
        return box

    def _document_widget(self, message: Message) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        icon = Gtk.Image.new_from_icon_name("x-office-document-symbolic")
        icon.set_pixel_size(28)
        box.append(icon)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1, hexpand=True)
        title = Gtk.Label(label=message.media_name or "Dokumen", xalign=0)
        title.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
        title.add_css_class("media-meta")
        size = media_lib.human_size(message.media_size)
        subtitle = Gtk.Label(label=size or "Dokumen", xalign=0)
        subtitle.add_css_class("media-sub")
        text.append(title)
        text.append(subtitle)
        box.append(text)
        if message.media_path:
            box.append(self._open_button(message.media_path))
        return box

    def _location_widget(self, message: Message) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.append(Gtk.Image.new_from_icon_name("mark-location-symbolic"))
        label = Gtk.Label(label=message.text or "Lokasi", xalign=0, hexpand=True)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.add_css_class("media-meta")
        box.append(label)
        coords = (message.media_name or "").split(",")
        if len(coords) == 2:
            button = Gtk.Button(label="Peta")
            button.add_css_class("flat")
            button.connect(
                "clicked",
                lambda *_: self._open_uri(
                    f"geo:{coords[0]},{coords[1]}"
                ),
            )
            box.append(button)
        return box

    def _simple_media_widget(self, icon_name: str, text: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        box.append(Gtk.Image.new_from_icon_name(icon_name))
        label = Gtk.Label(label=text, xalign=0)
        label.set_ellipsize(Pango.EllipsizeMode.END)
        label.add_css_class("media-meta")
        box.append(label)
        return box

    def _placeholder_media(self, icon_name: str, title: str, subtitle: str) -> Gtk.Widget:
        box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        box.set_size_request(190, -1)
        image = Gtk.Image.new_from_icon_name(icon_name)
        image.set_pixel_size(32)
        box.append(image)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=1)
        title_label = Gtk.Label(label=title, xalign=0)
        title_label.add_css_class("media-meta")
        subtitle_label = Gtk.Label(label=subtitle, xalign=0)
        subtitle_label.add_css_class("media-sub")
        text.append(title_label)
        text.append(subtitle_label)
        box.append(text)
        return box

    def _open_button(self, path: str) -> Gtk.Button:
        button = Gtk.Button(label="Buka")
        button.add_css_class("flat")
        button.connect("clicked", lambda *_: self._open_path(path))
        return button

    def _open_path(self, path: str) -> None:
        if not path:
            return
        try:
            launcher = Gtk.FileLauncher.new(Gio.File.new_for_path(path))
            launcher.launch(self.get_root(), None, None)
        except Exception:  # noqa: BLE001 - jangan gagalkan UI
            pass

    def _open_uri(self, uri: str) -> None:
        try:
            launcher = Gtk.UriLauncher.new(uri)
            launcher.launch(self.get_root(), None, None)
        except Exception:  # noqa: BLE001
            pass

    def _update_status(self, status_label: Gtk.Label | None, message: Message) -> None:
        if status_label is None:
            return
        text = STATUS_TEXT.get(message.status, "")
        status_label.set_text(text)
        status_label.set_visible(bool(text))
        # Hanya ubah kelas bila perlu: remove_css_class memicu validasi ulang
        # CSS untuk seluruh jendela, dan itu terjadi di setiap gelembung baru.
        if message.status == "failed":
            if not status_label.has_css_class("error"):
                status_label.add_css_class("error")
        elif status_label.has_css_class("error"):
            status_label.remove_css_class("error")

    # -- interaksi ----------------------------------------------------------

    def _on_send(self, _widget) -> None:
        text = self._entry.get_text().strip()
        if not text or self._conversation is None:
            return
        self._entry.set_text("")
        self.emit("send-requested", text)

    def _on_quick_chat(self, _button) -> None:
        if self._conversation is None:
            return
        self.emit("quick-chat-requested")

    def _on_attach(self, _button) -> None:
        dialog = Gtk.FileDialog()
        dialog.set_title("Lampirkan foto atau berkas")
        self._file_dialog = dialog
        dialog.open(self.get_root(), None, self._on_file_chosen)

    def _on_file_chosen(self, dialog: Gtk.FileDialog, result) -> None:  # noqa: ANN001
        try:
            file = dialog.open_finish(result)
        except GLib.Error:
            return
        if file is None:
            return
        path = file.get_path()
        if path:
            self._send_media_path(path)

    def _on_key_pressed(
        self,
        _controller: Gtk.EventControllerKey,
        keyval: int,
        _keycode: int,
        state: Gdk.ModifierType,
    ) -> bool:
        if keyval not in (Gdk.KEY_v, Gdk.KEY_V):
            return False
        if not (state & Gdk.ModifierType.CONTROL_MASK):
            return False
        clipboard = self._entry.get_clipboard()
        formats = clipboard.get_formats()
        if formats.contain_gtype(Gdk.Texture):
            clipboard.read_texture_async(None, self._on_clipboard_texture)
            return True
        # Sebagian aplikasi menaruh gambar hanya sebagai image/png, bukan
        # Gdk.Texture. Baca byte-nya agar Ctrl+V tetap berfungsi.
        if formats.contain_mime_type("image/png") or formats.contain_mime_type(
            "image/jpeg"
        ):
            clipboard.read_async(
                ["image/png", "image/jpeg"],
                GLib.PRIORITY_DEFAULT,
                None,
                self._on_clipboard_bytes,
                None,
            )
            return True
        return False

    def _on_clipboard_texture(self, clipboard: Gdk.Clipboard, result, *_args) -> None:  # noqa: ANN001
        try:
            texture = clipboard.read_texture_finish(result)
        except GLib.Error:
            return
        if texture is None:
            return
        target = media_lib.media_root("_temp") / f"paste-{time.time_ns()}.png"
        try:
            texture.save_to_png(str(target))
        except GLib.Error:
            return
        self._send_media_path(str(target))

    def _on_clipboard_bytes(self, clipboard: Gdk.Clipboard, result, *_args) -> None:  # noqa: ANN001
        """Tempel gambar yang hanya tersedia sebagai byte (bukan tekstur)."""
        try:
            stream, _mime = clipboard.read_finish(result)
        except GLib.Error:
            return
        if stream is None:
            return
        try:
            data = stream.read_bytes(16 * 1024 * 1024, None).get_data()
        except GLib.Error:
            return
        if not data:
            return
        target = media_lib.media_root("_temp") / f"paste-{time.time_ns()}.png"
        try:
            target.write_bytes(data)
        except OSError:
            return
        self._send_media_path(str(target))

    def _send_media_path(self, path: str) -> None:
        caption = self._entry.get_text().strip()
        if caption:
            self._entry.set_text("")
        self.emit("media-requested", path, caption)

    def _scroll_to_bottom(self) -> None:
        def scroll() -> bool:
            adjustment = self._scroller.get_vadjustment()
            adjustment.set_value(max(0.0, adjustment.get_upper() - adjustment.get_page_size()))
            return False

        GLib.idle_add(scroll)
        GLib.timeout_add(80, scroll)
