"""Antarmuka Account. UI hanya berbicara dengan lapisan ini."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from enum import Enum
from typing import Callable

from ..config import AccountConfig


class AccountState(str, Enum):
    OFFLINE = "offline"
    CONNECTING = "connecting"
    ONLINE = "online"
    ERROR = "error"


@dataclass
class IncomingMessage:
    """Pesan masuk yang sudah dinormalisasi dari backend apa pun."""

    chat_jid: str
    msg_id: str
    sender_jid: str
    sender_name: str
    text: str
    timestamp: int
    from_me: bool = False
    is_group: bool = False
    chat_title: str = ""
    # Nomor telepon pemilik chat (mis. "6281234"), bila backend bisa
    # memetakan LID ke JID telepon. Dipakai sebagai judul cadangan.
    phone: str = ""
    # Media. ``text`` tetap berisi caption (bisa kosong); UI memilih label
    # sendiri berdasarkan media_type. ``media_source`` adalah objek asli dari
    # backend (mis. protobuf WhatsApp) yang dipakai untuk mengunduh isinya;
    # nilainya hanya hidup selama proses aplikasi berjalan.
    media_type: str = ""
    media_mime: str = ""
    media_name: str = ""
    media_size: int = 0
    media_seconds: int = 0
    media_thumb: bytes = b""
    media_source: object | None = None

    def media_proto_bytes(self) -> bytes | None:
        """Serialisasi protobuf pesan asli agar media bisa diunduh ulang.

        ``media_source`` hanya hidup selama proses berjalan; menyimpan
        serialisasinya membuat media yang belum sempat terunduh tetap bisa
        diambil setelah aplikasi dibuka lagi.
        """
        source = self.media_source
        if source is None or not hasattr(source, "SerializeToString"):
            return None
        try:
            return source.SerializeToString()
        except Exception:
            return None


@dataclass
class MediaReady:
    """Isi media yang selesai diunduh dan disimpan ke disk."""

    chat_jid: str
    msg_id: str
    path: str
    thumb: str = ""
    mime: str = ""
    name: str = ""
    size: int = 0
    seconds: int = 0


@dataclass
class HistoryConversation:
    """Satu percakapan dari sinkronisasi riwayat (mis. setelah penautan)."""

    chat_jid: str
    title: str
    timestamp: int
    unread: int
    is_group: bool
    messages: list[IncomingMessage]
    phone: str = ""


@dataclass
class ContactInfo:
    """Nama/nomor kontak dari history sync atau pesan masuk.

    ``jid`` boleh berupa JID telepon (``@s.whatsapp.net``) maupun LID
    (``@lid``); keduanya disimpan agar judul bisa di-resolve dari mana pun
    pesan/percakapan itu datang.
    """

    jid: str
    name: str = ""
    phone: str = ""


@dataclass
class AvatarInfo:
    """Foto profil sebuah chat.

    ``data`` kosong berarti chat itu memang tidak punya foto (foto lama harus
    dihapus); kegagalan sementara tidak dikirim supaya cache tetap dipakai.
    """

    jid: str
    pic_id: str = ""
    data: bytes = b""


MessageHandler = Callable[[IncomingMessage], None]
StateHandler = Callable[[str, AccountState], None]
QrHandler = Callable[[str, str], None]
ErrorHandler = Callable[[str, str], None]
ChatTitleHandler = Callable[[str, str, str], None]
HistoryHandler = Callable[[str, list[HistoryConversation]], None]
ContactHandler = Callable[[str, list[ContactInfo]], None]
AvatarHandler = Callable[[str, list[AvatarInfo]], None]
MediaHandler = Callable[[str, list[MediaReady]], None]
# (account_id, kumpulan user-JID yang sedang online)
PresenceHandler = Callable[[str, set[str]], None]


def jid_user(jid: str) -> str:
    """'628123@s.whatsapp.net' -> '628123'."""
    return (jid or "").split("@", 1)[0]


def is_number(text: str) -> bool:
    """True bila teks hanya berisi angka (mis. nomor telepon / JID mentah)."""
    digits = (text or "").replace("+", "").replace("-", "").replace(" ", "")
    return bool(digits) and digits.isdigit()


class BaseAccount(ABC):
    """Satu koneksi ke satu layanan pesan.

    Catatan threading: callback (on_message/on_state/on_qr/on_error) boleh
    dipanggil dari thread mana pun. AccountManager yang akan memindahkannya
    ke main loop GTK.
    """

    kind = "base"

    def __init__(self, config: AccountConfig):
        self.config = config
        self.on_message: MessageHandler | None = None
        self.on_state: StateHandler | None = None
        self.on_qr: QrHandler | None = None
        self.on_error: ErrorHandler | None = None
        self.on_chat_title: ChatTitleHandler | None = None
        self.on_history: HistoryHandler | None = None
        self.on_contacts: ContactHandler | None = None
        self.on_avatars: AvatarHandler | None = None
        self.on_media: MediaHandler | None = None
        self.on_presence: PresenceHandler | None = None
        self._state = AccountState.OFFLINE

    # -- identitas ----------------------------------------------------------

    @property
    def id(self) -> str:
        return self.config.id

    @property
    def label(self) -> str:
        return self.config.label

    @property
    def short_label(self) -> str:
        return self.config.short_label

    @property
    def color(self) -> str:
        return self.config.color

    @property
    def state(self) -> AccountState:
        return self._state

    def _set_state(self, state: AccountState) -> None:
        self._state = state
        if self.on_state:
            self.on_state(self.id, state)

    def _emit_message(self, message: IncomingMessage) -> None:
        if self.on_message:
            self.on_message(message)

    def _emit_qr(self, data: str) -> None:
        if self.on_qr:
            self.on_qr(self.id, data)

    def _emit_error(self, text: str) -> None:
        if self.on_error:
            self.on_error(self.id, text)

    def _emit_chat_title(self, chat_jid: str, title: str) -> None:
        if self.on_chat_title:
            self.on_chat_title(self.id, chat_jid, title)

    def _emit_history(self, conversations: list[HistoryConversation]) -> None:
        if self.on_history and conversations:
            self.on_history(self.id, conversations)

    def _emit_contacts(self, contacts: list[ContactInfo]) -> None:
        if self.on_contacts and contacts:
            self.on_contacts(self.id, contacts)

    def _emit_avatars(self, avatars: list[AvatarInfo]) -> None:
        if self.on_avatars and avatars:
            self.on_avatars(self.id, avatars)

    def _emit_media(self, items: list[MediaReady]) -> None:
        if self.on_media and items:
            self.on_media(self.id, items)

    def _emit_presence(self, users: set[str]) -> None:
        if self.on_presence:
            self.on_presence(self.id, users)

    def refresh_contacts(self, jids: list[str]) -> None:
        """Minta backend memetakan JID (mis. LID) ke nama/nomor kontak.

        Backend tanpa konsep kontak boleh mengabaikan panggilan ini. Backend
        yang mendukung harus mengerjakannya di latar belakang dan memanggil
        ``_emit_contacts`` saat hasilnya siap.
        """
        return None

    def refresh_avatars(self, jids: list[str]) -> None:
        """Minta foto profil untuk daftar chat.

        Seperti ``refresh_contacts``: kerjakan di latar belakang lalu panggil
        ``_emit_avatars``. Backend tanpa foto profil boleh mengabaikannya.
        """
        return None

    def subscribe_presence(self, jids: list[str]) -> None:
        """Berlangganan status online/offline sejumlah JID/nomor.

        Backend yang mendukung harus mengerjakannya di latar belakang lalu
        memanggil ``_emit_presence`` saat status berubah. Pencocokan status
        bersifat per-JID (bukan “siapa saja yang online”), jadi jumlahnya bisa
        lebih kecil dari jumlah kontak.
        """
        return None

    def queue_media(self, messages: list[IncomingMessage]) -> None:
        """Unduh isi media dari pesan-pesan ini di latar belakang.

        Backend memanggil ``_emit_media`` untuk setiap berkas yang berhasil
        disimpan. Backend tanpa media boleh mengabaikannya.
        """
        return None

    def retry_media(self, rows) -> None:
        """Coba unduh ulang media dari baris database yang tersimpan.

        ``rows`` adalah baris tabel ``messages`` (sqlite3.Row) yang punya
        ``media_proto`` tetapi belum punya berkas. Backend yang mendukung
        memulihkan unduhan di latar belakang lalu memanggil ``_emit_media``.
        """
        return None

    def list_contacts(self) -> list[ContactInfo]:
        """Daftar kontak yang bisa dipakai untuk memulai obrolan baru."""
        return []

    def send_media(
        self,
        chat_jid: str,
        path: str,
        *,
        caption: str = "",
        kind: str = "",
        mime: str = "",
        name: str = "",
    ) -> None:
        """Kirim berkas media. Boleh memblokir; dipanggil di thread."""
        raise RuntimeError("backend ini belum mendukung pengiriman media")

    @abstractmethod
    def connect(self) -> None:
        """Mulai koneksi. Tidak boleh memblokir UI."""

    @abstractmethod
    def disconnect(self) -> None:
        ...

    @abstractmethod
    def send_text(self, chat_jid: str, text: str) -> None:
        """Kirim teks. Boleh memblokir; AccountManager memanggilnya di thread."""
