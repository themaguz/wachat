"""Model GObject yang dipakai UI. Tidak tahu apa-apa soal WhatsApp."""

from __future__ import annotations

import gi

from gi.repository import GObject


class Conversation(GObject.Object):
    """Satu thread chat, diidentifikasi pasangan (account_id, chat_jid)."""

    __gtype_name__ = "WachatConversation"

    account_id = GObject.Property(type=str, default="")
    chat_jid = GObject.Property(type=str, default="")
    title = GObject.Property(type=str, default="")
    snippet = GObject.Property(type=str, default="")
    timestamp = GObject.Property(type=int, default=0)
    unread = GObject.Property(type=int, default=0)
    is_group = GObject.Property(type=bool, default=False)
    account_label = GObject.Property(type=str, default="")
    account_color = GObject.Property(type=str, default="#3584e4")
    # Nomor telepon kontak pemilik chat (bukan nomor akun sendiri) dan
    # indeks akun 1-based untuk lencana sudut avatar.
    phone = GObject.Property(type=str, default="")
    account_index = GObject.Property(type=int, default=0)
    # Foto profil (byte gambar) dan penanda versinya. None = belum ada foto,
    # UI menampilkan inisial berwarna.
    avatar = GObject.Property(type=object)
    avatar_pic_id = GObject.Property(type=str, default="")

    @property
    def key(self) -> tuple[str, str]:
        return (self.account_id, self.chat_jid)

    def __repr__(self) -> str:
        return f"<Conversation {self.account_id}:{self.chat_jid} {self.title!r}>"


class Contact(GObject.Object):
    """Satu kontak untuk pemilih obrolan baru / dialog kontak."""

    __gtype_name__ = "WachatContact"

    account_id = GObject.Property(type=str, default="")
    account_label = GObject.Property(type=str, default="")
    account_color = GObject.Property(type=str, default="#3584e4")
    jid = GObject.Property(type=str, default="")
    name = GObject.Property(type=str, default="")
    phone = GObject.Property(type=str, default="")

    @property
    def key(self) -> tuple[str, str]:
        return (self.account_id, self.jid)

    def __repr__(self) -> str:
        return f"<Contact {self.account_id}:{self.jid} {self.name!r}>"


class Message(GObject.Object):
    """Satu pesan di dalam sebuah Conversation."""

    __gtype_name__ = "WachatMessage"

    account_id = GObject.Property(type=str, default="")
    chat_jid = GObject.Property(type=str, default="")
    msg_id = GObject.Property(type=str, default="")
    sender_jid = GObject.Property(type=str, default="")
    sender_name = GObject.Property(type=str, default="")
    text = GObject.Property(type=str, default="")
    timestamp = GObject.Property(type=int, default=0)
    from_me = GObject.Property(type=bool, default=False)
    status = GObject.Property(type=str, default="sent")
    # Media: jenis ("image"/"video"/"audio"/"document"/"sticker"/...),
    # lokasi berkas, pratinjau, MIME, nama berkas, ukuran, dan durasi.
    media_type = GObject.Property(type=str, default="")
    media_path = GObject.Property(type=str, default="")
    media_thumb = GObject.Property(type=str, default="")
    media_mime = GObject.Property(type=str, default="")
    media_name = GObject.Property(type=str, default="")
    media_size = GObject.Property(type=int, default=0)
    media_seconds = GObject.Property(type=int, default=0)
    # Thumbnail kecil yang ikut dikirim WhatsApp (byte JPEG/PNG).
    media_thumb_data = GObject.Property(type=object)

    @property
    def key(self) -> tuple[str, str]:
        return (self.account_id, self.chat_jid)

    def __repr__(self) -> str:
        return f"<Message {self.msg_id} {self.text[:20]!r}>"
