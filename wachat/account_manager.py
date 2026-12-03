"""AccountManager: jantung aplikasi.

Menggabungkan percakapan dari semua akun ke satu Gio.ListStore, menyimpan
ke SQLite, dan mengarahkan balasan ke akun pemilik percakapan.

Threading: semua state GTK/SQLite hanya disentuh di main loop. Callback
dari backend (yang berjalan di thread lain) masuk lewat antrean yang
dibangunkan oleh sebuah pipe, sehingga main loop hanya bangun saat benar-
benar ada pekerjaan (bukan timer polling).
"""

from __future__ import annotations

import dataclasses
import os
import mimetypes
import queue
import sys
import threading
import time
import uuid
from collections import defaultdict
from collections.abc import Callable
from pathlib import Path

import gi

from gi.repository import Gio, GLib, GObject

from .accounts.base import (
    AccountState,
    BaseAccount,
    ContactInfo,
    HistoryConversation,
    IncomingMessage,
    MediaReady,
    is_number,
    jid_user,
)
from . import media as media_lib
from . import quickchat
from .models import Conversation, Message
from .storage import Storage


class AccountManager(GObject.Object):
    __gtype_name__ = "WachatAccountManager"

    __gsignals__ = {
        # percakapan baru / berubah (judul, snippet, unread, urutan)
        "conversation-added": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        "conversation-updated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # percakapan dihapus oleh pengguna (menghapus obrolan / akun)
        "conversation-removed": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # riwayat lama selesai diimpor (daftar Conversation yang berubah)
        "history-imported": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # pesan baru / status pesan berubah (pending -> sent/failed)
        "message-added": (GObject.SignalFlags.RUN_FIRST, None, (object, object)),
        "message-updated": (GObject.SignalFlags.RUN_FIRST, None, (object,)),
        # isi media selesai diunduh: (account_id, chat_jid, msg_id, MediaReady)
        "media-updated": (GObject.SignalFlags.RUN_FIRST, None, (str, str, str, object)),
        # (account_id, state) / (account_id, data) / (account_id, pesan error)
        "account-state-changed": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
        "qr": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
        "error": (GObject.SignalFlags.RUN_FIRST, None, (str, str)),
        # daftar akun berubah (tambah/hapus/edit) atau status kehadiran berubah
        "accounts-changed": (GObject.SignalFlags.RUN_FIRST, None, ()),
        "presence-changed": (GObject.SignalFlags.RUN_FIRST, None, (str,)),
    }

    def __init__(self, storage: Storage):
        super().__init__()
        self.storage = storage
        self.accounts: dict[str, BaseAccount] = {}
        self.store = Gio.ListStore(item_type=Conversation)
        self._conversations: dict[tuple[str, str], Conversation] = {}
        # (account_id, jid) -> (nama, nomor). Sumber judul yang enak dibaca
        # menggantikan angka LID mentah. Dimuat dari tabel contacts.
        self._contacts: dict[tuple[str, str], tuple[str, str]] = {}
        # Cache daftar kontak untuk dialog obrolan baru/kontak. Membaca buku
        # telepon sesi neonize bisa memakan waktu, jadi hasilnya di-cache dan
        # pemuatan pertama dilakukan di thread latar belakang.
        self._contacts_cache: list[dict] | None = None
        self._contacts_cache_generation = 0
        # True berarti cache perlu disegarkan di latar belakang. Cache lama
        # tetap dipakai supaya dialog langsung terbuka (stale-while-revalidate).
        self._contacts_dirty = True
        self._contacts_loading = False
        # id sumber timeout penyegaran kontak yang ditunda; None bila tidak ada.
        self._contacts_refresh_id: int | None = None
        self._contacts_waiters: list[Callable[[list[dict]], None]] = []
        # (account_id, jid) -> (pic_id, bytes). Foto profil chat; dimuat dari
        # tabel avatars supaya langsung tampil tanpa menunggu jaringan.
        self._avatars: dict[tuple[str, str], tuple[str, bytes]] = {}
        # Quick Chat (khusus aplikasi ini): pesan cepat + balasan otomatis.
        self.quick_chat = quickchat.load()
        # Jeda balasan otomatis terakhir per chat, agar tidak membalas beruntun.
        self._auto_reply_last: dict[tuple[str, str], float] = {}
        # (account_id, nomor) -> nama dari buku telepon. Dipakai untuk menebak
        # apakah pengirim pesan adalah kontak atau bukan (balasan otomatis
        # bawaan hanya berlaku untuk non-kontak).
        self._phonebook_names: dict[tuple[str, str], str] = {}
        # (account_id) -> kumpulan nomor kontak yang sedang online.
        self._presence: dict[str, set[str]] = {}
        # Nomor yang sudah pernah diminta langganan presence per akun.
        self._presence_requested: dict[str, set[str]] = {}
        self._pending: dict[tuple[str, str], list[Message]] = defaultdict(list)
        self._active_key: tuple[str, str] | None = None
        self._post_queue: queue.Queue = queue.Queue()
        # Pipe sebagai pembangun main loop: thread lain menulis satu byte saat
        # mengantrekan pekerjaan, io_add_watch membangunkan main loop hanya saat
        # ada yang perlu diproses (menghindari timer 40 ms yang terus berjalan).
        self._wake_r, self._wake_w = os.pipe()
        os.set_blocking(self._wake_r, False)
        os.set_blocking(self._wake_w, False)
        GLib.io_add_watch(self._wake_r, GLib.IOCondition.IN, self._on_wake)

    # -- pendaftaran akun ---------------------------------------------------

    def add_account(self, account: BaseAccount) -> None:
        self.accounts[account.id] = account
        account_id = account.id
        account.on_message = lambda message, aid=account_id: self._on_account_message(aid, message)
        account.on_state = self._on_account_state
        account.on_qr = self._on_account_qr
        account.on_error = self._on_account_error
        account.on_chat_title = self._on_chat_title
        account.on_history = self._on_account_history
        account.on_contacts = lambda aid, contacts: self._post(
            self._apply_contacts, aid, contacts
        )
        account.on_avatars = lambda aid, avatars: self._post(
            self._apply_avatars, aid, avatars
        )
        account.on_media = lambda aid, items: self._post(
            self._apply_media, aid, items
        )
        account.on_presence = lambda aid, users: self._post(
            self._apply_presence, aid, users
        )
        self.storage.upsert_account(account.id, account.kind, account.label, account.color)
        self._invalidate_contacts_cache()
        self._refresh_account_indices()
        self.emit("accounts-changed")

    def _account_index(self, account_id: str) -> int:
        """Posisi 1-based akun dalam urutan tampilan (untuk lencana avatar)."""
        try:
            return list(self.accounts).index(account_id) + 1
        except ValueError:
            return 0

    def _refresh_account_indices(self) -> None:
        """Selaraskan label/warna/indeks akun pada semua percakapan hidup."""
        for conversation in self._conversations.values():
            account = self.accounts.get(conversation.account_id)
            if account is None:
                conversation.account_index = 0
                continue
            conversation.account_index = self._account_index(conversation.account_id)
            conversation.account_label = account.label
            conversation.account_color = account.color

    def _phone_for(self, account_id: str, jid: str) -> str:
        """Nomor telepon kontak untuk sebuah JID, bila bisa ditentukan."""
        if jid and jid.endswith("@s.whatsapp.net"):
            return jid_user(jid)
        cached = self._contacts.get((account_id, jid))
        if cached and cached[1]:
            return cached[1]
        return ""

    def _apply_presence(self, account_id: str, users: set[str]) -> bool:
        """Terima snapshot kontak online dari backend, lalu teruskan ke UI."""
        self._presence[account_id] = set(users)
        self.emit("presence-changed", account_id)
        return False

    def active_contact_count(self) -> int:
        """Jumlah kontak yang benar-benar sedang online di semua akun."""
        return sum(len(users) for users in self._presence.values())

    def _subscribe_presence(self, account_id: str | None = None) -> None:
        """Minta langganan presence untuk kontak yang punya percakapan."""
        target_ids = [account_id] if account_id else list(self.accounts)
        for aid in target_ids:
            account = self.accounts.get(aid)
            if account is None:
                continue
            requested = self._presence_requested.setdefault(aid, set())
            wanted: set[str] = set()
            for (conv_aid, _jid), conversation in self._conversations.items():
                if conv_aid != aid or conversation.is_group:
                    continue
                phone = conversation.phone or self._phone_for(aid, conversation.chat_jid)
                if phone and is_number(phone):
                    wanted.add(phone)
            fresh = sorted(wanted - requested)
            if not fresh:
                continue
            requested.update(fresh)
            try:
                account.subscribe_presence(fresh)
            except Exception as exc:  # noqa: BLE001 - presence bersifat best-effort
                print(f"wachat: gagal berlangganan presence {aid}: {exc}", file=sys.stderr)

    def update_account_meta(self, account_id: str, label: str, color: str) -> bool:
        """Ubah label & warna akun yang sudah terpasang, di memori dan config."""
        account = self.accounts.get(account_id)
        if account is None:
            return False
        label = label.strip()
        if not label:
            return False
        account.config = dataclasses.replace(account.config, label=label, color=color)
        try:
            from .config import update_account as _update_config

            _update_config(account_id, label=label, color=color)
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan pembaruan UI
            print(f"wachat: gagal menyimpan akun {account_id}: {exc}", file=sys.stderr)
        try:
            self.storage.upsert_account(account_id, account.kind, label, color)
        except Exception as exc:  # noqa: BLE001
            print(f"wachat: gagal memperbarui DB akun {account_id}: {exc}", file=sys.stderr)
        for conversation in self._conversations.values():
            if conversation.account_id == account_id:
                conversation.account_label = label
                conversation.account_color = color
        self._invalidate_contacts_cache()
        self._refresh_account_indices()
        self.emit("accounts-changed")
        return True

    def connect_all(self) -> None:
        for account in self.accounts.values():
            if not account.config.enabled:
                continue
            try:
                account.connect()
            except Exception as exc:  # noqa: BLE001 - tampilkan di UI
                account._set_state(AccountState.ERROR)  # noqa: SLF001
                self.emit("error", account.id, str(exc))

    def shutdown(self) -> None:
        """Hentikan semua akun saat aplikasi keluar.

        Loop ``connect()`` neonize hanya berhenti ketika StopAll dipanggil;
        menyalakan event global itu membuat seluruh worker kembali lebih dulu,
        sehingga penutupan jadi cepat dan tidak crash.
        """
        try:
            from neonize.events import event as stop_event

            stop_event.set()
        except Exception:  # noqa: BLE001 - neonize belum tentu terpasang
            pass
        for account in self.accounts.values():
            try:
                shutdown = getattr(account, "shutdown", None)
                if shutdown is not None:
                    shutdown()
                else:
                    account.disconnect()
            except Exception:  # noqa: BLE001 - saat keluar aplikasi
                pass

    # -- hapus akun ---------------------------------------------------------

    def remove_account(self, account_id: str) -> bool:
        """Hapus akun dari aplikasi: putuskan perangkat, buang data & sesi.

        Mengembalikan True bila akun memang ada. Pekerjaan jaringan (logout)
        dijalankan di thread terpisah supaya UI tidak membeku.
        """
        account = self.accounts.pop(account_id, None)
        if account is None:
            return False

        # Buang percakapan akun ini dari daftar hidup lebih dulu.
        for (aid, _jid), conversation in list(self._conversations.items()):
            if aid != account_id:
                continue
            self._conversations.pop(conversation.key, None)
            self._pending.pop(conversation.key, None)
            if self._active_key == conversation.key:
                self._active_key = None
            self._drop_from_store(conversation)
            self.emit("conversation-removed", conversation)

        # Bersihkan data tersimpan (obrolan, pesan, kontak, foto).
        try:
            self.storage.delete_account_data(account_id)
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan penghapusan
            print(f"wachat: gagal menghapus data akun {account_id}: {exc}", file=sys.stderr)
        for store in (self._contacts, self._avatars):
            for key in [k for k in store if k[0] == account_id]:
                store.pop(key, None)
        self._presence.pop(account_id, None)
        self._presence_requested.pop(account_id, None)
        self._invalidate_contacts_cache()
        self._refresh_account_indices()
        self.emit("accounts-changed")

        # Lepas perangkat & hapus sesi di latar belakang. logout() menyentuh
        # jaringan, jadi tidak boleh di main loop.
        def _drop() -> None:
            remover = getattr(account, "remove_session", None)
            try:
                if remover is not None:
                    remover()
                else:
                    account.disconnect()
            except Exception as exc:  # noqa: BLE001 - tetap lanjut
                print(f"wachat: gagal menghapus sesi {account_id}: {exc}", file=sys.stderr)

        threading.Thread(target=_drop, name=f"wa-remove-{account_id}", daemon=True).start()
        return True

    def delete_conversation(self, conversation: Conversation) -> None:
        """Hapus satu obrolan beserta pesannya (dari DB dan daftar hidup)."""
        key = conversation.key
        self._conversations.pop(key, None)
        self._pending.pop(key, None)
        if self._active_key == key:
            self._active_key = None
        try:
            self.storage.delete_conversation(conversation.account_id, conversation.chat_jid)
        except Exception as exc:  # noqa: BLE001 - tetap hapus dari UI
            print(f"wachat: gagal menghapus obrolan: {exc}", file=sys.stderr)
        self._drop_from_store(conversation)
        self.emit("conversation-removed", conversation)

    def _drop_from_store(self, conversation: Conversation) -> None:
        """Keluarkan percakapan dari Gio.ListStore berdasarkan key-nya."""
        store = self.store
        for index in range(store.get_n_items()):
            item = store.get_item(index)
            if item is not None and item.key == conversation.key:
                store.remove(index)
                return

    def mark_conversation_read(self, conversation: Conversation) -> None:
        """Tandai obrolan sudah dibaca tanpa membukanya."""
        if not conversation.unread:
            return
        conversation.unread = 0
        self.storage.mark_read(conversation.account_id, conversation.chat_jid)
        self.emit("conversation-updated", conversation)

    # -- riwayat ------------------------------------------------------------

    def load_history(self) -> None:
        # Buang percakapan hantu (tanpa timestamp & tanpa pesan) yang sempat
        # tersimpan oleh history sync lama: baris semacam itu tampil kosong
        # tanpa judul maupun cuplikan.
        try:
            pruned = self.storage.prune_empty_conversations()
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan start
            pruned = 0
            print(f"wachat: gagal membersihkan percakapan kosong: {exc}", file=sys.stderr)
        if pruned:
            print(f"wachat: {pruned} percakapan kosong dibuang", file=sys.stderr)
        # Status/siaran/channel yang sempat tersimpan juga dibuang: bukan obrolan.
        try:
            ignored = self.storage.prune_ignored_conversations()
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan start
            ignored = 0
            print(f"wachat: gagal membersihkan siaran: {exc}", file=sys.stderr)
        if ignored:
            print(f"wachat: {ignored} baris siaran/status dibuang", file=sys.stderr)
        # Gelembung media hantu dari bug lama (semua pesan tertandai gambar
        # tanpa isi) dibersihkan supaya tidak tampil "Media tidak tersedia".
        try:
            broken = self.storage.prune_broken_media()
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan start
            broken = 0
            print(f"wachat: gagal membersihkan media rusak: {exc}", file=sys.stderr)
        if broken:
            print(f"wachat: {broken} gelembung media kosong dibuang", file=sys.stderr)
        self._load_contacts()
        self._load_avatars()

        # Cuplikan & waktu di ``conversations`` bisa basi (mis. tetap "Foto"
        # padahal pesannya sudah dibuang atau teks). Bangun ulang dari pesan
        # yang benar-benar ada supaya daftar chat tidak menyesatkan.
        latest = self.storage.latest_message_rows()

        # load_conversations() sudah terurut last_ts DESC, jadi cukup di-append
        # (O(n)) alih-alih menyisipkan satu per satu (O(n^2)).
        for row in self.storage.load_conversations():
            account = self.accounts.get(row["account_id"])
            snippet = row["last_snippet"] or ""
            timestamp = row["last_ts"] or 0
            latest_row = latest.get((row["account_id"], row["chat_jid"]))
            if latest_row is not None:
                message = self._message_from_row(latest_row)
                snippet = self._snippet_for(message)
                timestamp = int(message.timestamp or 0) or timestamp
            else:
                # Tidak ada pesan tersisa: jangan tampilkan cuplikan basi.
                snippet = ""
            conversation = Conversation(
                account_id=row["account_id"],
                chat_jid=row["chat_jid"],
                title=self._best_title(
                    row["account_id"], row["chat_jid"], row["title"] or ""
                ),
                snippet=snippet,
                timestamp=timestamp,
                unread=row["unread"] or 0,
                is_group=bool(row["is_group"]),
                account_label=account.label if account else row["account_id"],
                account_color=account.color if account else "#3584e4",
                phone=self._phone_for(row["account_id"], row["chat_jid"]) if not row["is_group"] else "",
                account_index=self._account_index(row["account_id"]),
            )
            cached = self._avatars.get((row["account_id"], row["chat_jid"]))
            if cached:
                conversation.avatar_pic_id = cached[0]
                conversation.avatar = cached[1]
            self._conversations[conversation.key] = conversation
            self.store.append(conversation)

        # Tulis balik cuplikan yang sudah diperbaiki agar konsisten saat
        # diperbarui lagi oleh pesan berikutnya.
        try:
            self.storage.refresh_conversation_snippets(
                {
                    (c.account_id, c.chat_jid): (c.snippet, c.timestamp)
                    for c in self._conversations.values()
                }
            )
        except Exception as exc:  # noqa: BLE001 - jangan gagalkan start
            print(f"wachat: gagal menyegarkan cuplikan: {exc}", file=sys.stderr)

        # Judul LID masih berupa angka sampai kontak dipetakan backend.
        self._request_contacts()
        # Foto profil diambil di latar belakang; cache di atas tampil dulu.
        self._request_avatars()

    # -- nama kontak --------------------------------------------------------

    def _load_contacts(self) -> None:
        for row in self.storage.load_contacts():
            jid = row["jid"]
            if jid:
                name = row["name"] or ""
                phone = row["phone"] or ""
                self._contacts[(row["account_id"], jid)] = (name, phone)
                self._remember_phonebook_name(row["account_id"], phone, name)

    def _remember_phonebook_name(self, account_id: str, phone: str, name: str) -> None:
        """Catat nama buku telepon per nomor untuk deteksi non-kontak.

        Hanya entri yang punya nama sekaligus nomor yang dianggap kontak.
        Kontak turunan pesan (``_remember_contact``) menyimpan nomor tanpa
        nama, jadi tidak ikut terhitung sebagai kontak.
        """
        phone = (phone or "").strip()
        name = self._clean_name(name)
        if not phone or not name or is_number(name):
            return
        self._phonebook_names[(account_id, phone)] = name

    # -- foto profil --------------------------------------------------------

    def _load_avatars(self) -> None:
        for row in self.storage.load_avatars():
            data = row["data"]
            if data:
                self._avatars[(row["account_id"], row["jid"])] = (
                    row["pic_id"] or "",
                    bytes(data),
                )

    def _request_avatars(
        self, account_id: str | None = None, jids: list[str] | None = None
    ) -> None:
        """Minta foto profil chat di latar belakang (backend yang mengunduh)."""
        if jids is None:
            pairs = [
                (aid, jid)
                for (aid, jid) in self._conversations
                if account_id is None or aid == account_id
            ]
        else:
            pairs = [(account_id, jid) for jid in jids if account_id]

        by_account: dict[str, list[str]] = defaultdict(list)
        for aid, jid in pairs:
            if _has_avatar(jid):
                by_account[aid].append(jid)

        for aid, items in by_account.items():
            account = self.accounts.get(aid)
            refresh = getattr(account, "refresh_avatars", None)
            if refresh is None:
                continue
            try:
                refresh(items)
            except Exception as exc:  # noqa: BLE001 - jangan gagalkan UI
                print(f"wachat: gagal meminta foto profil: {exc}", file=sys.stderr)

    def _apply_avatars(self, account_id: str, avatars) -> bool:
        for item in avatars:
            jid = getattr(item, "jid", "")
            if not jid:
                continue
            key = (account_id, jid)
            data = getattr(item, "data", b"") or b""
            pic_id = getattr(item, "pic_id", "") or ""
            if data:
                current = self._avatars.get(key)
                if current and current[0] == pic_id and current[1] == data:
                    continue
                self._avatars[key] = (pic_id, data)
                self.storage.save_avatar(account_id, jid, pic_id, data)
            else:
                # WhatsApp menyatakan chat ini tidak punya foto lagi.
                if key not in self._avatars:
                    continue
                del self._avatars[key]
                self.storage.delete_avatar(account_id, jid)
            conversation = self._conversations.get(key)
            if conversation is not None:
                conversation.avatar_pic_id = pic_id
                conversation.avatar = data or None
        return False

    def _avatar_for(self, account_id: str, jid: str):
        return self._avatars.get((account_id, jid))

    def _apply_media(self, account_id: str, items: list[MediaReady]) -> bool:
        for item in items:
            if not item.msg_id:
                continue
            self.storage.update_media(
                account_id,
                item.msg_id,
                path=item.path,
                thumb=item.thumb,
                mime=item.mime,
                name=item.name,
                size=item.size,
                seconds=item.seconds,
            )
            self.emit(
                "media-updated",
                account_id,
                item.chat_jid,
                item.msg_id,
                item,
            )
        return False

    # -- obrolan baru -------------------------------------------------------

    def start_conversation(
        self,
        account_id: str,
        chat_jid: str,
        title: str = "",
        *,
        is_group: bool = False,
    ) -> Conversation | None:
        """Buka (atau buat) percakapan baru tanpa menunggu pesan pertama."""
        account = self.accounts.get(account_id)
        if account is None or not chat_jid:
            return None
        key = (account_id, chat_jid)
        existing = self._conversations.get(key)
        if existing is not None:
            return existing

        now = int(time.time())
        conversation = Conversation(
            account_id=account_id,
            chat_jid=chat_jid,
            title=self._best_title(account_id, chat_jid, title),
            snippet="",
            timestamp=now,
            unread=0,
            is_group=is_group,
            account_label=account.label,
            account_color=account.color,
            phone="" if is_group else self._phone_for(account_id, chat_jid),
            account_index=self._account_index(account_id),
        )
        cached_avatar = self._avatar_for(account_id, chat_jid)
        if cached_avatar:
            conversation.avatar_pic_id = cached_avatar[0]
            conversation.avatar = cached_avatar[1]
        self._conversations[key] = conversation
        self.storage.upsert_conversation(
            account_id,
            chat_jid,
            title=conversation.title,
            is_group=is_group,
            last_ts=now,
            last_snippet="",
            unread=0,
        )
        self._insert_sorted(conversation)
        self._request_avatars(account_id, [chat_jid])
        self._subscribe_presence(account_id)
        self.emit("conversation-added", conversation)
        return conversation

    def cached_contacts(self) -> list[dict] | None:
        """Daftar kontak yang sudah siap, atau None bila perlu dimuat dulu."""
        if self._contacts_cache is None:
            return None
        return list(self._contacts_cache)

    def load_contacts_async(self, callback: Callable[[list[dict]], None]) -> None:
        """Muat kontak tanpa memblokir main loop.

        Bila cache sudah ada, daftar langsung diberikan (walau mungkin sedikit
        usang) sehingga dialog obrolan baru/kontak terbuka seketika, lalu
        penyegaran berjalan diam-diam di latar belakang. Dulu setiap pembukaan
        dialog menunggu backend membaca seluruh tabel kontak dari file sesi,
        dan itulah yang membuat dialog terasa berat. Cache kosong hanya pada
        pemuatan pertama, yang kini dipanaskan saat aplikasi mulai
        (:meth:`prime_contacts`).
        """
        if self._contacts_cache is not None:
            callback(list(self._contacts_cache))
            if not self._contacts_dirty:
                return
            # Cache usang: dialog sudah dapat data lama, tapi ikut daftar tunggu
            # agar diperbarui lagi sekali saat penyegaran latar belakang selesai.
            self._contacts_waiters.append(callback)
            # Tunda penyegaran sampai dialog selesai dilukis. Bila worker dibaca
            # seketika, ia berebut GIL tepat saat dialog digambar sehingga terasa
            # berat. Cache lama sudah dipakai, jadi menunda sedikit tidak masalah.
            self._schedule_contacts_refresh()
            return
        self._contacts_waiters.append(callback)
        # Cache kosong hanya pada pemuatan paling awal; di sini tidak ada data
        # lama untuk ditampilkan, jadi refresh dijalankan segera.
        self._start_contacts_refresh()

    def _schedule_contacts_refresh(self, delay_ms: int = 150) -> None:
        """Jadwalkan penyegaran kontak setelah jeda singkat.

        Memberi kesempatan dialog yang baru dibuka untuk dilukis lebih dulu,
        sehingga membangun daftar kontak besar tidak berebut GIL dengan
        penggambaran UI.
        """
        if self._contacts_loading or self._contacts_refresh_id is not None:
            return
        self._contacts_refresh_id = GLib.timeout_add(delay_ms, self._on_scheduled_refresh)

    def _on_scheduled_refresh(self) -> bool:
        self._contacts_refresh_id = None
        self._start_contacts_refresh()
        return False

    def prime_contacts(self) -> None:
        """Bangun cache kontak di latar belakang saat aplikasi mulai.

        Dengan begitu pembukaan dialog obrolan baru/kontak yang pertama pun
        langsung memakai cache alih-alih menunggu pembacaan session SQLite.
        """
        self.load_contacts_async(lambda _rows: None)

    def _start_contacts_refresh(self) -> None:
        if self._contacts_loading:
            return
        self._contacts_loading = True
        # Snapshot state UI di main loop agar worker tidak membaca dict yang
        # sedang diubah oleh pesan/history sync.
        sources = [
            (account.id, account.label, account.color, getattr(account, "list_contacts", None))
            for account in self.accounts.values()
        ]
        contacts = dict(self._contacts)
        generation = self._contacts_cache_generation
        threading.Thread(
            target=self._contacts_worker,
            args=(sources, contacts, generation),
            name="wa-contacts-all",
            daemon=True,
        ).start()

    def _contacts_worker(self, sources, contacts, generation: int) -> None:
        try:
            rows = self._collect_contacts(sources, contacts)
        except Exception as exc:  # noqa: BLE001 - jangan matikan aplikasi
            print(f"wachat: gagal memuat daftar kontak: {exc}", file=sys.stderr)
            rows = []
        self._post(self._finish_contacts_load, rows, generation)

    def _finish_contacts_load(self, rows: list[dict], generation: int) -> bool:
        self._contacts_loading = False
        # Selalu publikasikan hasil: dialog berikutnya bisa langsung memakainya.
        # Bila data berubah saat pemuatan berlangsung, tandai perlu disegarkan.
        self._contacts_cache = rows
        self._contacts_dirty = generation != self._contacts_cache_generation
        waiters, self._contacts_waiters = self._contacts_waiters, []
        for callback in waiters:
            try:
                callback(list(rows))
            except Exception as exc:  # noqa: BLE001 - satu dialog gagal
                print(f"wachat: dialog kontak gagal diperbarui: {exc}", file=sys.stderr)
        return False

    def _invalidate_contacts_cache(self) -> None:
        """Tandai cache kontak usang tanpa membuangnya.

        Cache lama tetap dipakai supaya dialog berikutnya langsung terbuka;
        penyegaran dilakukan diam-diam saat daftar kontak diminta lagi.
        """
        self._contacts_dirty = True
        self._contacts_cache_generation += 1

    def all_contacts(self) -> list[dict]:
        """Gabungan kontak semua akun untuk dialog obrolan baru.

        Pemanggil UI sebaiknya memakai :meth:`load_contacts_async`; metode ini
        tetap tersedia untuk pemakaian non-GTK dan memakai cache bila ada.
        """
        if self._contacts_cache is not None:
            return list(self._contacts_cache)
        sources = [
            (account.id, account.label, account.color, getattr(account, "list_contacts", None))
            for account in self.accounts.values()
        ]
        rows = self._collect_contacts(sources, dict(self._contacts))
        self._contacts_cache = rows
        self._contacts_dirty = False
        return list(rows)

    @staticmethod
    def _collect_contacts(sources, contacts_snapshot: dict) -> list[dict]:
        rows: list[dict] = []
        seen: set[tuple[str, str]] = set()
        snapshot_accounts = {account_id for (account_id, _jid) in contacts_snapshot}

        def add(account_id: str, label: str, color: str, jid: str, name: str, phone: str) -> None:
            if not jid or jid.endswith("@g.us"):
                return
            identity = phone or jid_user(jid)
            key = (account_id, identity)
            if not identity or key in seen:
                return
            seen.add(key)
            rows.append(
                {
                    "account_id": account_id,
                    "account_label": label,
                    "account_color": color,
                    "jid": jid,
                    "name": (name or "").strip() or phone or jid_user(jid),
                    "phone": phone or jid_user(jid),
                }
            )

        for account_id, label, color, lister in sources:
            # Akun yang sudah punya kontak di snapshot tidak perlu membaca
            # ulang buku telepon dari file sesi: snapshot (self._contacts)
            # sudah berisi hasil sync penuh dan dimuat dari tabel contacts saat
            # aplikasi mulai. Membaca file sesi mahal (query SQLite penuh) dan
            # itulah yang dulu membuat dialog obrolan baru/kontak lambat.
            # lister() tetap dipakai sebagai cadangan untuk akun yang belum
            # tersinkron (mis. pertama kali dibuka sebelum sync selesai).
            if lister is None or account_id in snapshot_accounts:
                continue
            try:
                contacts = lister()
            except Exception as exc:  # noqa: BLE001 - daftar kontak opsional
                print(f"wachat: gagal membaca kontak {account_id}: {exc}", file=sys.stderr)
                continue
            for contact in contacts:
                jid = getattr(contact, "jid", "")
                phone = getattr(contact, "phone", "") or jid_user(jid)
                add(account_id, label, color, jid, getattr(contact, "name", ""), phone)

        for (account_id, jid), (name, phone) in contacts_snapshot.items():
            if jid.endswith("@lid"):
                continue
            account = None
            for source_id, label, color, _lister in sources:
                if source_id == account_id:
                    account = (label, color)
                    break
            if account is None:
                continue
            add(account_id, account[0], account[1], jid, name, phone)

        rows.sort(key=lambda row: (row["name"] or "").lower())
        return rows


    @staticmethod
    def _clean_name(value: str) -> str:
        """Buang nama rusak hasil ``str()`` protobuf (mis. VerifiedName).

        Sebelumnya backend bisa mengisi nama pengirim dengan dump proto
        seperti ``Certificate { ... }`` ketika Pushname kosong. Nama semacam
        itu tidak layak ditampilkan, jadi diperlakukan sebagai kosong.
        """
        value = (value or "").strip()
        if "Certificate {" in value or "\n" in value or "\r" in value:
            return ""
        return value

    def _best_title(self, account_id: str, jid: str, *candidates: str) -> str:
        """Pilih judul yang paling enak dibaca untuk sebuah percakapan.

        Urutan: nama kontak yang tersimpan di perangkat < kandidat lain <
        nomor telepon < JID mentah. Nama profil hanya dipakai bila kontak
        tidak disimpan, dan angka LID mentah tidak pernah jadi judul.
        """
        raw = jid_user(jid)
        name, phone = self._contacts.get((account_id, jid), ("", ""))

        def usable(value: str) -> str:
            value = self._clean_name(value)
            if (
                not value
                or value == raw
                or is_number(value)
                or value.startswith("Tidak dikenal")
            ):
                return ""
            return value

        # Nama dari buku telepon perangkat selalu menang.
        value = usable(name)
        if value:
            return value
        for candidate in candidates:
            value = usable(candidate)
            if value:
                return value
        # Cadangan terakhir sebelum JID: nomor telepon, lalu kandidat angka
        # apa pun yang bukan JID percakapan ini.
        if phone and phone != raw:
            return phone
        for candidate in candidates:
            value = (candidate or "").strip()
            if value and value != raw:
                return value
        # LID mentah tidak berarti apa-apa bagi pengguna. Tampilkan penanda
        # singkat yang masih bisa dibedakan, bukan deretan 15 angka.
        if jid.endswith("@lid") and is_number(raw):
            return f"Tidak dikenal \u00b7{raw[-4:]}"
        return raw or "Tanpa nama"

    def _remember_contact(
        self, account_id: str, jid: str, *, name: str = "", phone: str = ""
    ) -> bool:
        """Ingat nama/nomor untuk sebuah JID. Angka mentah tidak disimpan."""
        if not jid:
            return False
        name = (name or "").strip()
        phone = (phone or "").strip()
        name = self._clean_name(name)
        if is_number(name):
            name = ""
        current_name, current_phone = self._contacts.get((account_id, jid), ("", ""))
        new_name = name or current_name
        new_phone = phone or current_phone
        if (new_name, new_phone) == (current_name, current_phone):
            return False
        self._contacts[(account_id, jid)] = (new_name, new_phone)
        self.storage.upsert_contact(account_id, jid, name=new_name, phone=new_phone)
        self._invalidate_contacts_cache()
        return True

    def _request_contacts(
        self, account_id: str | None = None, jids: list[str] | None = None
    ) -> None:
        """Minta backend memetakan JID LID ke nama/nomor.

        Dipanggil saat riwayat dimuat, setelah history sync, dan ketika akun
        online (store kontak WhatsApp baru bisa dibaca setelah terhubung).
        """
        if jids is None:
            pairs = [
                (aid, jid)
                for (aid, jid) in self._conversations
                if not jid.endswith("@g.us")
                and (account_id is None or aid == account_id)
            ]
        else:
            pairs = [
                (account_id, jid)
                for jid in jids
                if account_id and jid and not jid.endswith("@g.us")
            ]

        by_account: dict[str, list[str]] = defaultdict(list)
        for aid, jid in pairs:
            by_account[aid].append(jid)

        for aid, items in by_account.items():
            account = self.accounts.get(aid)
            refresh = getattr(account, "refresh_contacts", None)
            if refresh is None:
                continue
            try:
                refresh(items)
            except Exception as exc:  # noqa: BLE001 - jangan gagalkan UI
                print(f"wachat: gagal meminta kontak: {exc}", file=sys.stderr)

    def _apply_contacts(self, account_id: str, contacts: list[ContactInfo]) -> bool:
        if not contacts:
            return False
        self.storage.upsert_contacts(account_id, contacts)
        for contact in contacts:
            if not contact.jid:
                continue
            name = (contact.name or "").strip()
            if is_number(name):
                name = ""
            current_name, current_phone = self._contacts.get(
                (account_id, contact.jid), ("", "")
            )
            self._contacts[(account_id, contact.jid)] = (
                name or current_name,
                (contact.phone or "").strip() or current_phone,
            )
            self._remember_phonebook_name(account_id, contact.phone, name)
        self._invalidate_contacts_cache()

        # Perbaiki judul percakapan yang masih berupa angka (mis. LID mentah).
        for (aid, jid), conversation in list(self._conversations.items()):
            if aid != account_id or conversation.is_group:
                continue
            cached = self._contacts.get((account_id, jid))
            if cached and cached[1] and cached[1] != conversation.phone:
                conversation.phone = cached[1]
                self.emit("conversation-updated", conversation)
            better = self._best_title(account_id, jid, conversation.title)
            if better and better != conversation.title:
                conversation.title = better
                self._persist_conversation(conversation)
                self.emit("conversation-updated", conversation)
        # Sekarang nomor kontak lebih banyak diketahui: segarkan presence.
        self._subscribe_presence(account_id)
        return False

    # -- quick chat ---------------------------------------------------------

    def set_quick_chat(self, config: dict) -> None:
        """Ganti seluruh konfigurasi Quick Chat (dinormalisasi)."""
        self.quick_chat = quickchat.normalize(config)

    def save_quick_chat(self) -> bool:
        """Tulis konfigurasi Quick Chat ke settings.json."""
        return quickchat.save(self.quick_chat)

    def conversation_title(self, account_id: str, chat_jid: str) -> str:
        """Judul percakapan yang dikenal, atau string kosong."""
        conversation = self._conversations.get((account_id, chat_jid))
        return conversation.title if conversation is not None else ""

    def _is_known_contact(self, account_id: str, jid: str, phone: str = "") -> bool:
        """True bila JID/nomor ini terdaftar sebagai kontak buku telepon.

        Dipakai balasan otomatis bawaan agar hanya menyapa pengirim yang belum
        dikenal. Entri kontak tanpa nama (turunan pesan) tidak dihitung.
        """
        name, _stored_phone = self._contacts.get((account_id, jid), ("", ""))
        if name:
            return True
        number = (phone or "").strip() or jid_user(jid)
        return bool(number) and (account_id, number) in self._phonebook_names

    def _maybe_auto_reply(self, account_id: str, incoming: IncomingMessage) -> None:
        """Kirim balasan otomatis untuk pesan masuk bila aturannya cocok.

        Dua tingkatan: aturan khusus per obrolan menang atas balasan bawaan
        untuk non-kontak. Jeda (cooldown) menahan balasan beruntun sekaligus
        mencegah loop antar dua bot.
        """
        auto = self.quick_chat.get("auto_reply") or {}
        rules = auto.get("rules") or {}
        if not auto.get("enabled") and not rules:
            return
        key = (account_id, incoming.chat_jid)
        conversation = self._conversations.get(key)
        if conversation is None:
            return

        rule_key = quickchat.rule_key(account_id, incoming.chat_jid)
        rule = rules.get(rule_key)
        text = ""
        if rule is not None and rule.get("enabled"):
            if rule.get("once") and rule.get("last_reply"):
                return
            text = (rule.get("text") or "").strip()
            if not text:
                return
        else:
            rule = None
            default_text = (auto.get("text") or "").strip()
            if (
                auto.get("enabled")
                and default_text
                and not self._is_known_contact(
                    account_id, incoming.chat_jid, incoming.phone
                )
            ):
                text = default_text
                rule_key = ""

        if not text:
            return

        now = time.time()
        cooldown = int(auto.get("cooldown") or 0)
        last = self._auto_reply_last.get(key, 0.0)
        if cooldown and now - last < cooldown:
            return
        self._auto_reply_last[key] = now

        if rule_key and rule is not None:
            rule["last_reply"] = now
            self.save_quick_chat()
        self.send(conversation, text)

    def get_messages(self, conversation: Conversation, limit: int = 200) -> list[Message]:
        rows = self.storage.load_messages(
            conversation.account_id, conversation.chat_jid, limit=limit
        )
        return [self._message_from_row(row) for row in rows]

    def _message_from_row(self, row) -> Message:  # noqa: ANN001
        return Message(
            account_id=row["account_id"],
            chat_jid=row["chat_jid"],
            msg_id=row["msg_id"],
            sender_jid=row["sender_jid"],
            sender_name=row["sender_name"],
            text=row["text"],
            timestamp=row["timestamp"],
            from_me=bool(row["from_me"]),
            status=row["status"],
            media_type=row["media_type"] or "",
            media_path=row["media_path"] or "",
            media_thumb=row["media_thumb"] or "",
            media_mime=row["media_mime"] or "",
            media_name=row["media_name"] or "",
            media_size=row["media_size"] or 0,
            media_seconds=row["media_seconds"] or 0,
            media_thumb_data=bytes(row["media_thumb_data"])
            if row["media_thumb_data"]
            else None,
        )

    def conversation_for(self, account_id: str, chat_jid: str) -> Conversation | None:
        return self._conversations.get((account_id, chat_jid))

    # -- interaksi UI -------------------------------------------------------

    def open_conversation(self, conversation: Conversation) -> None:
        self._active_key = conversation.key
        if conversation.unread:
            conversation.unread = 0
            self.storage.mark_read(conversation.account_id, conversation.chat_jid)

    def close_conversation(self) -> None:
        self._active_key = None

    def send(self, conversation: Conversation, text: str) -> Message | None:
        text = text.strip()
        if not text:
            return None
        account = self.accounts.get(conversation.account_id)
        if account is None:
            self.emit("error", conversation.account_id, "akun tidak ditemukan")
            return None

        now = int(time.time())
        message = Message(
            account_id=conversation.account_id,
            chat_jid=conversation.chat_jid,
            msg_id=f"local-{uuid.uuid4().hex}",
            sender_jid="me",
            sender_name="Saya",
            text=text,
            timestamp=now,
            from_me=True,
            status="pending",
        )
        self.storage.add_message(
            account_id=message.account_id,
            chat_jid=message.chat_jid,
            msg_id=message.msg_id,
            sender_jid=message.sender_jid,
            sender_name=message.sender_name,
            text=message.text,
            timestamp=message.timestamp,
            from_me=True,
            status="pending",
        )
        self._pending[conversation.key].append(message)

        conversation.snippet = self._snippet_for(message)
        conversation.timestamp = now
        self._persist_conversation(conversation)
        self._ensure_order(conversation)
        self.emit("message-added", conversation, message)
        self.emit("conversation-updated", conversation)

        threading.Thread(
            target=self._deliver,
            args=(account, conversation.key, message),
            name=f"send-{account.id}",
            daemon=True,
        ).start()
        return message

    def send_media(
        self,
        conversation: Conversation,
        source_path: str,
        *,
        caption: str = "",
        kind: str = "",
        mime: str = "",
        name: str = "",
    ) -> Message | None:
        """Kirim gambar/berkas. Berkas disalin dulu agar tetap bisa dibuka."""
        account = self.accounts.get(conversation.account_id)
        if account is None:
            self.emit("error", conversation.account_id, "akun tidak ditemukan")
            return None
        source = Path(source_path)
        if not source.exists():
            self.emit("error", conversation.account_id, "berkas tidak ditemukan")
            return None

        name = name or source.name
        mime = mime or (mimetypes.guess_type(name)[0] or "")
        kind = kind or media_lib.guess_kind(mime, name)
        caption = (caption or "").strip()
        now = int(time.time())
        msg_id = f"local-{uuid.uuid4().hex}"
        try:
            stored, thumb = media_lib.save_outgoing(
                conversation.account_id,
                msg_id,
                source,
                kind=kind,
                mime=mime,
                name=name,
            )
        except Exception as exc:  # noqa: BLE001 - tampilkan di UI
            self.emit("error", conversation.account_id, f"gagal menyiapkan media: {exc}")
            return None

        message = Message(
            account_id=conversation.account_id,
            chat_jid=conversation.chat_jid,
            msg_id=msg_id,
            sender_jid="me",
            sender_name="Saya",
            text=caption,
            timestamp=now,
            from_me=True,
            status="pending",
            media_type=kind,
            media_path=stored,
            media_thumb=thumb,
            media_mime=mime,
            media_name=name,
            media_size=source.stat().st_size,
        )
        self.storage.add_message(
            account_id=message.account_id,
            chat_jid=message.chat_jid,
            msg_id=message.msg_id,
            sender_jid=message.sender_jid,
            sender_name=message.sender_name,
            text=message.text,
            timestamp=message.timestamp,
            from_me=True,
            status="pending",
            media_type=kind,
            media_path=stored,
            media_thumb=thumb,
            media_mime=mime,
            media_name=name,
            media_size=message.media_size,
        )
        self._pending[conversation.key].append(message)

        conversation.snippet = self._snippet_for(message)
        conversation.timestamp = now
        self._persist_conversation(conversation)
        self._ensure_order(conversation)
        self.emit("message-added", conversation, message)
        self.emit("conversation-updated", conversation)

        threading.Thread(
            target=self._deliver_media,
            args=(account, conversation.key, message),
            name=f"send-media-{account.id}",
            daemon=True,
        ).start()
        return message

    def _snippet_for(self, message: Message) -> str:
        text = " ".join((message.text or "").split())
        if text:
            return text
        kind = message.media_type
        if not kind:
            # Pesan tanpa teks maupun media: jangan tampilkan label palsu.
            return ""
        if kind == "document" and message.media_name:
            return f"\U0001f4c4 {message.media_name}"
        icons = {
            "image": "\U0001f4f7",
            "sticker": "\U0001f3a8",
            "video": "\U0001f3ac",
            "audio": "\U0001f3a4",
            "location": "\U0001f4cd",
            "contact": "\U0001f464",
            "revoked": "\U0001f6ab",
        }
        return f"{icons.get(kind, '')} {media_lib.kind_label(kind, message.media_name)}".strip()

    def _deliver(self, account: BaseAccount, key: tuple[str, str], message: Message) -> None:
        try:
            account.send_text(message.chat_jid, message.text)
        except Exception as exc:  # noqa: BLE001 - laporkan ke UI
            self._post(self._mark_failed, key, message, str(exc))
            return
        self._post(self._mark_sent, key, message)

    def _deliver_media(
        self, account: BaseAccount, key: tuple[str, str], message: Message
    ) -> None:
        try:
            account.send_media(
                message.chat_jid,
                message.media_path,
                caption=message.text,
                kind=message.media_type,
                mime=message.media_mime,
                name=message.media_name,
            )
        except Exception as exc:  # noqa: BLE001 - laporkan ke UI
            self._post(self._mark_failed, key, message, str(exc))
            return
        self._post(self._mark_sent, key, message)

    def _mark_sent(self, key: tuple[str, str], message: Message) -> bool:
        if message.status == "pending":
            message.status = "sent"
            self.storage.update_status(message.account_id, message.msg_id, "sent")
            self._forget_pending(key, message)
            self.emit("message-updated", message)
        return False

    def _mark_failed(self, key: tuple[str, str], message: Message, error: str) -> bool:
        if message.status == "pending":
            message.status = "failed"
            self.storage.update_status(message.account_id, message.msg_id, "failed")
            self._forget_pending(key, message)
            self.emit("message-updated", message)
            self.emit("error", message.account_id, f"gagal mengirim: {error}")
        return False

    def _forget_pending(self, key: tuple[str, str], message: Message) -> None:
        pending = self._pending.get(key)
        if pending and message in pending:
            pending.remove(message)

    def _post(self, func, *args) -> None:
        """Antrekan pekerjaan dari thread lain; main loop yang mengeksekusi.

        GLib.idle_add dari thread non-main tidak selalu dieksekusi pada
        beberapa kombinasi PyGObject/GTK, jadi dipakai antrean eksplisit.
        """
        self._post_queue.put((func, args))
        try:
            os.write(self._wake_w, b"\x00")
        except (BlockingIOError, OSError):
            pass

    def _on_wake(self, fd, _condition) -> bool:  # noqa: ANN001
        # Kosongkan pipe, lalu proses seluruh antrean.
        while True:
            try:
                if not os.read(fd, 4096):
                    break
            except (BlockingIOError, OSError):
                break
        self._drain_posts()
        return True

    def _drain_posts(self) -> bool:
        # Proses sampai antrean benar-benar kosong; handler boleh mengantrekan
        # pekerjaan baru selama pemrosesan.
        while True:
            try:
                func, args = self._post_queue.get_nowait()
            except queue.Empty:
                break
            try:
                func(*args)
            except Exception as exc:  # noqa: BLE001 - jangan hentikan drain
                print(f"wachat: error di main loop: {exc}", file=sys.stderr)
        return False

    # -- callback dari backend ---------------------------------------------

    def _on_account_message(self, account_id: str, message: IncomingMessage) -> None:
        self._post(self._handle_incoming, message, account_id)

    def _on_account_state(self, account_id: str, state: AccountState) -> None:
        self._post(self._emit_state, account_id, state.value)

    def _emit_state(self, account_id: str, state: str) -> bool:
        self.emit("account-state-changed", account_id, state)
        if state == AccountState.ONLINE.value:
            # Store kontak baru bisa dibaca setelah klien terhubung.
            self._request_contacts(account_id)
            self._request_avatars(account_id)
            # Media yang belum sempat terunduh sebelum aplikasi ditutup
            # dicoba lagi sekarang (protobuf-nya tersimpan di database).
            self._retry_pending_media(account_id)
            # Mulai pantau kehadiran kontak yang punya percakapan.
            self._subscribe_presence(account_id)
        elif state in (AccountState.OFFLINE.value, AccountState.ERROR.value):
            if self._presence.pop(account_id, None) is not None:
                self.emit("presence-changed", account_id)
        return False

    def _retry_pending_media(self, account_id: str) -> None:
        """Unduh ulang media yang belum punya berkas tapi protobuf-nya ada."""
        account = self.accounts.get(account_id)
        retry = getattr(account, "retry_media", None)
        if retry is None:
            return
        try:
            rows = self.storage.pending_media(account_id)
        except Exception as exc:  # noqa: BLE001 - media opsional
            print(f"wachat: gagal membaca media tertunda: {exc}", file=sys.stderr)
            return
        if not rows:
            return
        try:
            retry(rows)
        except Exception as exc:  # noqa: BLE001 - media opsional
            print(f"wachat: gagal mengunduh ulang media: {exc}", file=sys.stderr)

    def _on_account_qr(self, account_id: str, data: str) -> None:
        self._post(self._emit_qr, account_id, data)

    def _emit_qr(self, account_id: str, data: str) -> bool:
        self.emit("qr", account_id, data)
        return False

    def _on_account_error(self, account_id: str, text: str) -> None:
        self._post(self._emit_error, account_id, text)

    def _emit_error(self, account_id: str, text: str) -> bool:
        self.emit("error", account_id, text)
        return False

    def _on_chat_title(self, account_id: str, chat_jid: str, title: str) -> None:
        self._post(self._apply_chat_title, account_id, chat_jid, title)

    def _apply_chat_title(self, account_id: str, chat_jid: str, title: str) -> bool:
        conversation = self._conversations.get((account_id, chat_jid))
        if conversation is None or not title or conversation.title == title:
            return False
        conversation.title = title
        self._persist_conversation(conversation)
        self.emit("conversation-updated", conversation)
        return False

    # -- riwayat awal -------------------------------------------------------

    def _on_account_history(
        self, account_id: str, conversations: list[HistoryConversation]
    ) -> None:
        self._post(self._apply_history, account_id, conversations)

    def _apply_history(
        self, account_id: str, conversations: list[HistoryConversation]
    ) -> bool:
        account = self.accounts.get(account_id)
        if account is None or not conversations:
            return False

        # Entri tanpa timestamp dan tanpa pesan adalah percakapan hantu dari
        # sync awal; jangan disimpan agar daftar chat tidak berisi baris kosong.
        conversations = [
            item for item in conversations if item.timestamp > 0 or item.messages
        ]
        if not conversations:
            return False

        self.storage.import_history(account_id, conversations)

        added: list[Conversation] = []
        updated: list[Conversation] = []
        for item in conversations:
            key = (account_id, item.chat_jid)
            if not item.is_group:
                self._remember_contact(account_id, item.chat_jid, phone=item.phone)

            conversation = self._conversations.get(key)
            is_new = conversation is None
            title_changed = False
            if conversation is None:
                conversation = Conversation(
                    account_id=account_id,
                    chat_jid=item.chat_jid,
                    title=self._best_title(account_id, item.chat_jid, item.title),
                    snippet="",
                    timestamp=item.timestamp,
                    unread=0 if key == self._active_key else item.unread,
                    is_group=item.is_group,
                    account_label=account.label,
                    account_color=account.color,
                    phone="" if item.is_group else (item.phone or self._phone_for(account_id, item.chat_jid)),
                    account_index=self._account_index(account_id),
                )
                cached_avatar = self._avatar_for(account_id, item.chat_jid)
                if cached_avatar:
                    conversation.avatar_pic_id = cached_avatar[0]
                    conversation.avatar = cached_avatar[1]
                self._conversations[key] = conversation
                title_changed = True
            else:
                better = self._best_title(
                    account_id, item.chat_jid, item.title, conversation.title
                )
                if better != conversation.title:
                    conversation.title = better
                    title_changed = True

            if item.messages:
                last = max(item.messages, key=lambda message: message.timestamp)
                if last.timestamp >= conversation.timestamp:
                    conversation.timestamp = last.timestamp
                    conversation.snippet = self._snippet_for(last)
            elif item.timestamp > conversation.timestamp:
                conversation.timestamp = item.timestamp

            if title_changed:
                self._persist_conversation(conversation)

            (added if is_new else updated).append(conversation)

        # Sisipkan percakapan baru lalu urutkan sekali per bongkah riwayat,
        # bukan memanggil _ensure_order() (O(n)) untuk tiap percakapan.
        for conversation in added:
            self.store.append(conversation)
        if added or updated:
            self._sort_store()

        for conversation in added:
            self.emit("conversation-added", conversation)
        for conversation in updated:
            self.emit("conversation-updated", conversation)
        if added or updated:
            self.emit("history-imported", added + updated)
        self._request_contacts(
            account_id,
            [item.chat_jid for item in conversations if item.chat_jid.endswith("@lid")],
        )
        self._request_avatars(account_id, [item.chat_jid for item in conversations])
        pending_media = [
            message
            for item in conversations
            for message in item.messages
            if message.media_source is not None and message.media_type
        ]
        if pending_media:
            try:
                account.queue_media(pending_media)
            except Exception as exc:  # noqa: BLE001 - media opsional
                print(f"wachat: gagal mengunduh media: {exc}", file=sys.stderr)
        return False

    # -- pesan masuk --------------------------------------------------------

    def _handle_incoming(self, incoming: IncomingMessage, account_id: str | None) -> bool:
        account_id = account_id or ""
        account = self.accounts.get(account_id)
        if account is None:
            return False
        key = (account_id, incoming.chat_jid)

        if incoming.from_me and self._reconcile_own_message(key, incoming):
            return False

        # Ingat nomor kontak dari pesan langsung supaya judul tidak berupa
        # angka LID mentah. Nama profil tidak disimpan sebagai nama kontak:
        # nama yang tersimpan di perangkat (dikirim backend lewat chat_title)
        # yang boleh menang.
        if not incoming.is_group:
            self._remember_contact(
                account_id,
                incoming.chat_jid,
                phone=incoming.phone,
            )
            if not incoming.phone and incoming.chat_jid.endswith("@lid"):
                self._request_contacts(account_id, [incoming.chat_jid])
        elif not incoming.from_me:
            # Nama pengirim grup mungkin sudah dikenal dari kontak/history.
            known = self._contacts.get((account_id, incoming.sender_jid), ("", ""))[0]
            if known:
                incoming.sender_name = known

        conversation = self._conversations.get(key)
        is_new = conversation is None
        if conversation is None:
            conversation = Conversation(
                account_id=account_id,
                chat_jid=incoming.chat_jid,
                title=self._best_title(
                    account_id,
                    incoming.chat_jid,
                    incoming.chat_title,
                    "" if incoming.from_me or incoming.is_group else incoming.sender_name,
                ),
                snippet="",
                timestamp=incoming.timestamp,
                unread=0,
                is_group=incoming.is_group,
                account_label=account.label,
                account_color=account.color,
                phone="" if incoming.is_group else (incoming.phone or self._phone_for(account_id, incoming.chat_jid)),
                account_index=self._account_index(account_id),
            )
            cached_avatar = self._avatar_for(account_id, incoming.chat_jid)
            if cached_avatar:
                conversation.avatar_pic_id = cached_avatar[0]
                conversation.avatar = cached_avatar[1]
            else:
                # Chat baru: ambil fotonya sekali di latar belakang.
                self._request_avatars(account_id, [incoming.chat_jid])
            self._conversations[key] = conversation
            self._insert_sorted(conversation)
            self._subscribe_presence(account_id)
        else:
            better = self._best_title(
                account_id,
                incoming.chat_jid,
                incoming.chat_title,
                conversation.title,
            )
            if better != conversation.title:
                conversation.title = better

        inserted = self.storage.add_message(
            account_id=account_id,
            chat_jid=incoming.chat_jid,
            msg_id=incoming.msg_id or f"srv-{uuid.uuid4().hex}",
            sender_jid=incoming.sender_jid,
            sender_name=incoming.sender_name,
            text=incoming.text,
            timestamp=incoming.timestamp,
            from_me=incoming.from_me,
            status="sent",
            media_type=incoming.media_type,
            media_mime=incoming.media_mime,
            media_name=incoming.media_name,
            media_size=incoming.media_size,
            media_seconds=incoming.media_seconds,
            media_thumb_data=incoming.media_thumb,
            media_proto=incoming.media_proto_bytes(),
        )
        if not inserted:
            return False

        message = Message(
            account_id=account_id,
            chat_jid=incoming.chat_jid,
            msg_id=incoming.msg_id,
            sender_jid=incoming.sender_jid,
            sender_name=incoming.sender_name,
            text=incoming.text,
            timestamp=incoming.timestamp,
            from_me=incoming.from_me,
            status="sent",
            media_type=incoming.media_type,
            media_mime=incoming.media_mime,
            media_name=incoming.media_name,
            media_size=incoming.media_size,
            media_seconds=incoming.media_seconds,
            media_thumb_data=incoming.media_thumb or None,
        )

        conversation.snippet = self._snippet_for(message)
        conversation.timestamp = incoming.timestamp
        if not incoming.from_me and key != self._active_key:
            conversation.unread += 1
        self._persist_conversation(conversation)
        self._ensure_order(conversation)

        if incoming.media_source is not None and incoming.media_type:
            try:
                account.queue_media([incoming])
            except Exception as exc:  # noqa: BLE001 - media opsional
                print(f"wachat: gagal mengunduh media: {exc}", file=sys.stderr)

        if is_new:
            self.emit("conversation-added", conversation)
        self.emit("message-added", conversation, message)
        self.emit("conversation-updated", conversation)

        # Balasan otomatis Quick Chat: hanya untuk pesan masuk dari orang lain
        # di obrolan pribadi (bukan grup, bukan pesan kita sendiri).
        if not incoming.from_me and not incoming.is_group:
            self._maybe_auto_reply(account_id, incoming)
        return False

    def _reconcile_own_message(self, key: tuple[str, str], incoming: IncomingMessage) -> bool:
        """Cocokkan gema pesan sendiri dengan pesan optimistis yang dikirim UI."""
        for pending in list(self._pending.get(key, [])):
            same_text = pending.text == incoming.text
            close_in_time = abs(pending.timestamp - incoming.timestamp) <= 120
            if not (same_text and close_in_time):
                continue
            local_id = pending.msg_id
            pending.msg_id = incoming.msg_id or local_id
            pending.timestamp = incoming.timestamp
            pending.status = "sent"
            self.storage.reconcile_message(
                pending.account_id, local_id, pending.msg_id, pending.timestamp
            )
            self._forget_pending(key, pending)
            self.emit("message-updated", pending)
            return True
        return False

    # -- penyimpanan & urutan ----------------------------------------------

    def _persist_conversation(self, conversation: Conversation) -> None:
        self.storage.upsert_conversation(
            conversation.account_id,
            conversation.chat_jid,
            title=conversation.title,
            is_group=conversation.is_group,
            last_ts=conversation.timestamp,
            last_snippet=conversation.snippet,
            unread=conversation.unread,
        )

    @staticmethod
    def _compare_by_recency(a: Conversation, b: Conversation, _data=None) -> int:
        """Urut menurun berdasarkan timestamp (terbaru lebih dulu)."""
        if a.timestamp < b.timestamp:
            return 1
        if a.timestamp > b.timestamp:
            return -1
        return 0

    def _sort_store(self) -> None:
        if self.store.get_n_items() > 1:
            self.store.sort(self._compare_by_recency)

    def _insert_sorted(self, conversation: Conversation) -> None:
        """Sisipkan percakapan pada posisi urut (binary search).

        Daftar selalu terurut menurun, jadi posisi bisa dicari dalam O(log n)
        alih-alih memindai seluruh isi ListStore dari Python.
        """
        lo, hi = 0, self.store.get_n_items()
        while lo < hi:
            mid = (lo + hi) // 2
            if self.store.get_item(mid).timestamp >= conversation.timestamp:
                lo = mid + 1
            else:
                hi = mid
        self.store.insert(lo, conversation)

    def _ensure_order(self, conversation: Conversation) -> None:
        store = self.store
        for index in range(store.get_n_items()):
            item = store.get_item(index)
            if item is not None and item.key == conversation.key:
                # Timestamp percakapan ini baru berubah. Diurut ulang di tempat
                # (bukan hapus + sisip) supaya baris yang sedang dipilih tidak
                # kehilangan seleksi -- itulah yang membuat obrolan ikut
                # tertutup setiap kali kita mengirim pesan.
                self._sort_store()
                return
        self._insert_sorted(conversation)


def _has_avatar(jid: str) -> bool:
    """Status dan newsletter tidak punya foto profil yang bisa diambil."""
    if not jid or "@" not in jid:
        return False
    return jid.rsplit("@", 1)[-1] not in {"broadcast", "newsletter", "call"}
