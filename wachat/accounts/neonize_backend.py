"""Backend WhatsApp lewat neonize (binding Python untuk whatsmeow).

Disesuaikan dengan neonize 0.12.x:
- event didaftarkan lewat ``client.event(MessageEv)`` dan ``client.event.qr(...)``
- field pesan ada di ``Info.MessageSource`` (Chat, Sender, IsFromMe, IsGroup)
- nama pengirim ada di ``Info.Pushname``
- riwayat awal diterima lewat ``HistorySyncEv`` saat penautan baru

Catatan: protokol tidak resmi, nomor berisiko dibatasi. Panggilan suara/video
tidak didukung. Media belum ditangani; hanya teks.
"""

from __future__ import annotations

import mimetypes
import queue as queue_module
import shutil
import sqlite3
import sys
import threading
import time
import urllib.request
from pathlib import Path

from ..config import AccountConfig, data_dir
from ..media import guess_kind, save_incoming
from .base import (
    AccountState,
    AvatarInfo,
    BaseAccount,
    ContactInfo,
    HistoryConversation,
    IncomingMessage,
    MediaReady,
    is_number,
    jid_user,
)


class NeonizeAccount(BaseAccount):
    kind = "neonize"

    def __init__(self, config: AccountConfig):
        super().__init__(config)
        self._client = None
        self._thread: threading.Thread | None = None
        self._stop = threading.Event()
        self._group_names: dict[str, str] = {}
        self._group_pending: set[str] = set()
        self._session_existed = False
        self._qr_shown = False
        self._contact_lock = threading.Lock()
        self._contact_pending: set[str] = set()
        self._contact_done: set[str] = set()
        self._avatar_lock = threading.Lock()
        self._avatar_pending: set[str] = set()
        self._avatar_done: set[str] = set()
        # Antrean unduhan media: satu pekerja berurutan agar banyak foto dalam
        # satu riwayat tidak membuka puluhan koneksi sekaligus.
        self._media_queue: queue_module.Queue = queue_module.Queue()
        self._media_worker: threading.Thread | None = None
        self._media_lock = threading.Lock()
        self._media_done: set[str] = set()
        # Pesan yang sedang menunggu diunduh (mencegah antre ganda sebelum
        # unduhan pertama selesai).
        self._media_queued: set[str] = set()
        # True setelah sinkronisasi kontak penuh dijalankan sekali per sesi.
        self._contacts_synced = False
        # Cache nama kontak dari database sesi (dibaca ulang tiap 30 detik).
        self._contact_cache: tuple[float, dict[str, str], dict[str, str], dict[str, str]] | None = None
        # Status online kontak per sesi. Diisi dari event PresenceEv.
        self._online: set[str] = set()
        self._presence_lock = threading.RLock()
        self._presence_requested: set[str] = set()

    # -- sesi ---------------------------------------------------------------

    def session_path(self):
        name = (self.config.session or self.config.id).strip() or self.config.id
        path = data_dir() / "sessions" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    # -- siklus hidup -------------------------------------------------------

    def connect(self) -> None:
        try:
            from neonize.client import NewClient
            from neonize.events import ConnectedEv, HistorySyncEv, MessageEv, PresenceEv
        except ImportError as exc:  # pragma: no cover - tergantung lingkungan
            raise RuntimeError(
                "neonize belum terpasang. Jalankan ./setup.sh di folder proyek."
            ) from exc

        self._stop.clear()
        self._session_existed = self.session_path().exists()
        self._qr_shown = False
        with self._contact_lock:
            self._contact_done.clear()
            self._contact_pending.clear()
        with self._avatar_lock:
            self._avatar_done.clear()
            self._avatar_pending.clear()
        self._contact_cache = None
        self._contacts_synced = False
        with self._media_lock:
            self._media_done.clear()
            self._media_queued.clear()
        with self._presence_lock:
            self._online.clear()
            self._presence_requested.clear()
        client = NewClient(str(self.session_path()))
        client.event.qr(self._handle_qr)
        client.event(ConnectedEv)(self._handle_connected)
        client.event(MessageEv)(self._handle_message_event)
        client.event(HistorySyncEv)(self._handle_history_event)
        client.event(PresenceEv)(self._handle_presence)
        self._client = client
        self._set_state(AccountState.CONNECTING)
        self._thread = threading.Thread(
            target=self._run, args=(client,), name=f"wa-{self.id}", daemon=True
        )
        self._thread.start()

    def _run(self, client) -> None:  # noqa: ANN001
        try:
            client.connect()
        except Exception as exc:  # noqa: BLE001 - laporkan ke UI
            if self._client is client and not self._stop.is_set():
                self._emit_error(f"koneksi gagal: {exc}")
                self._set_state(AccountState.ERROR)
            return
        if self._client is client and not self._stop.is_set():
            self._set_state(AccountState.OFFLINE)

    def request_relink(self) -> None:
        """Putuskan tautan perangkat lalu mulai penautan baru (QR).

        WhatsApp hanya mengirim riwayat chat saat perangkat baru ditautkan,
        jadi tautkan ulang adalah cara sah untuk mengimpor daftar chat lama.
        Berbeda dengan :meth:`remove_session`, sesi lama dipakai untuk
        ``logout`` sehingga perangkat benar-benar dilepas di sisi WhatsApp.
        """
        threading.Thread(
            target=self._relink_worker, name=f"wa-relink-{self.id}", daemon=True
        ).start()

    def _relink_worker(self) -> None:
        client = self._client
        try:
            if client is not None:
                client.logout()
        except Exception as exc:  # noqa: BLE001 - tetap coba sesi baru
            text = str(exc)
            # Sesi yang belum pernah tertaut memang tidak punya device JID.
            if "doesn't contain a device JID" not in text:
                self._emit_error(f"gagal memutus tautan: {text}")
        # Tunggu worker koneksi benar-benar berhenti sebelum sesi ditimpa,
        # agar logout dan penulisan ulang berkas sesi tidak berebut.
        self._teardown(timeout=5.0)
        self._remove_session_files()
        self.connect()

    # -- informasi sesi -----------------------------------------------------

    @property
    def was_existing_session(self) -> bool:
        """True bila koneksi ini memakai sesi lama (tanpa penautan baru)."""
        return self._session_existed

    @property
    def qr_shown(self) -> bool:
        """True bila koneksi ini melewati penautan QR."""
        return self._qr_shown

    def disconnect(self) -> None:
        """Hentikan koneksi tanpa memblokir pemanggil.

        Aman dipanggil dari main loop saat aplikasi keluar: ``stop()`` hanya
        membatalkan konteks Go (tidak menunggu), lalu ``Disconnect`` dijalankan
        di thread terpisah supaya UI tidak membeku dan tidak crash.
        """
        self._teardown(timeout=None)

    def shutdown(self) -> None:
        """Hentikan koneksi untuk keluar; tunggu sebentar agar rapi."""
        self._teardown(timeout=1.5)

    def remove_session(self) -> None:
        """Hentikan koneksi dan hapus berkas sesi tanpa memulai penautan baru.

        Dipakai saat pengguna menghapus akun: perangkat dilepas di sisi
        WhatsApp dan berkas sesi dibuang, sehingga aplikasi tidak meminta scan
        QR lagi keesokan harinya.
        """
        client = self._client
        try:
            if client is not None:
                client.logout()
        except Exception:  # noqa: BLE001 - sesi mungkin belum pernah tertaut
            pass
        self._teardown(timeout=5.0)
        self._remove_session_files()

    def _teardown(self, *, timeout: float | None) -> None:
        """Tandai berhenti, batalkan konteks Go, lalu putuskan koneksi."""
        self._stop.set()
        client, self._client = self._client, None
        thread, self._thread = self._thread, None
        if client is not None:
            try:
                client.stop()  # batalkan konteks Go agar connect() kembali
            except Exception:  # noqa: BLE001 - saat mematikan aplikasi
                pass
            try:
                client.disconnect()
            except Exception:  # noqa: BLE001 - saat mematikan aplikasi
                pass
        if thread is not None and timeout is not None:
            thread.join(timeout)
        self._set_state(AccountState.OFFLINE)

    def _remove_session_files(self) -> None:
        """Hapus berkas/folder sesi neonize untuk akun ini."""
        path = self.session_path()
        try:
            if path.is_dir():
                shutil.rmtree(path, ignore_errors=True)
            else:
                path.unlink()
        except FileNotFoundError:
            pass
        except OSError as exc:  # noqa: BLE001 - tetap lanjut walau gagal
            print(f"[{self.id}] gagal menghapus sesi: {exc}", file=sys.stderr)

    # -- event --------------------------------------------------------------

    def _handle_qr(self, _client, data) -> None:  # noqa: ANN001
        self._qr_shown = True
        if isinstance(data, (bytes, bytearray)):
            text = bytes(data).decode("utf-8", "replace")
        else:
            text = str(data)
        # Tetap tampilkan QR di terminal sebagai cadangan.
        try:
            import segno

            segno.make_qr(text).terminal(compact=True)
        except Exception:  # noqa: BLE001 - hanya tampilan tambahan
            pass
        self._emit_qr(text)

    def _handle_connected(self, _client, _event) -> None:  # noqa: ANN001
        self._set_state(AccountState.ONLINE)
        if not self._contacts_synced:
            self._contacts_synced = True
            threading.Thread(
                target=self._sync_contacts_worker,
                name=f"wa-csync-{self.id}",
                daemon=True,
            ).start()

    def _handle_presence(self, _client, event) -> None:  # noqa: ANN001
        """Catat status online/offline kontak dari event PresenceEv."""
        jid = self._jid_str(getattr(event, "From", None))
        if not jid or jid.endswith("@g.us"):
            return
        user = jid_user(jid)
        if not user or not user.isdigit():
            return
        unavailable = bool(getattr(event, "Unavailable", False))
        with self._presence_lock:
            if unavailable:
                self._online.discard(user)
            else:
                self._online.add(user)
            snapshot = set(self._online)
        self._emit_presence(snapshot)

    def subscribe_presence(self, jids: list[str]) -> None:
        """Berlangganan status online untuk daftar JID/nomor (best-effort)."""
        if self._client is None or not jids:
            return
        phones: list[str] = []
        for jid in dict.fromkeys(jids or []):
            user = jid_user(jid) if "@" in (jid or "") else (jid or "")
            user = "".join(ch for ch in user if ch.isdigit())
            if not user:
                continue
            with self._presence_lock:
                if user in self._presence_requested:
                    continue
                self._presence_requested.add(user)
            phones.append(user)
        if not phones:
            return
        threading.Thread(
            target=self._subscribe_presence_worker,
            args=(phones,),
            name=f"wa-presence-{self.id}",
            daemon=True,
        ).start()

    def _subscribe_presence_worker(self, phones: list[str]) -> None:
        client = self._client
        if client is None:
            return
        from neonize.utils.jid import build_jid

        for phone in phones:
            if self._stop.is_set() or self._client is not client:
                return
            try:
                client.subscribe_presence(build_jid(phone))
            except Exception:  # noqa: BLE001 - kontak bisa menolak presence
                pass

    def _sync_contacts_worker(self) -> None:
        """Minta buku telepon lengkap dari WhatsApp lalu simpan namanya.

        Nama yang tersimpan di perangkat adalah sumber judul chat yang benar;
        sinkronisasi penuh membuat kontak lama ikut punya nama, bukan angka LID.
        """
        client = self._client
        if client is None:
            return
        try:
            client.fetch_app_state("regular", full_sync=True)
        except Exception as exc:  # noqa: BLE001 - sebagian akun menolak full sync
            try:
                client.fetch_app_state("regular")
            except Exception as exc2:  # noqa: BLE001
                print(
                    f"[{self.id}] sinkronisasi kontak gagal: {exc2}",
                    file=sys.stderr,
                )
        # Baca ulang file sesi: whatsmeow menulisnya setelah sinkronisasi.
        self._contact_cache = None
        with self._contact_lock:
            self._contact_done.clear()
        try:
            lid_map, saved, push = self._session_contacts()
        except Exception as exc:  # noqa: BLE001 - jangan matikan thread
            print(f"[{self.id}] gagal membaca kontak sesi: {exc}", file=sys.stderr)
            return
        own = self._own_phone()
        contacts: list[ContactInfo] = []
        seen: set[str] = set()
        # Nama tersimpan (buku telepon) tersimpan pada key nomor telepon,
        # sedangkan chat modern ber-key LID. Resolusi LID->nomor wajib,
        # lalu nama tersimpan harus menang atas nama profil untuk SEMUA key.
        for jid in set(saved) | set(push):
            if jid.endswith("@lid"):
                pn = lid_map.get(jid_user(jid), "")
            elif jid.endswith("@s.whatsapp.net"):
                pn = jid_user(jid)
            else:
                pn = ""
            pn_jid = f"{pn}@s.whatsapp.net" if pn else ""
            name = (
                saved.get(jid, "")
                or (saved.get(pn_jid, "") if pn_jid else "")
                or push.get(jid, "")
                or (push.get(pn_jid, "") if pn_jid else "")
            )
            if not name or is_number(name):
                continue
            if own and pn == own:
                continue
            if jid not in seen:
                seen.add(jid)
                contacts.append(ContactInfo(jid=jid, name=name, phone=pn))
            if pn_jid and pn_jid != jid and pn_jid not in seen:
                seen.add(pn_jid)
                contacts.append(ContactInfo(jid=pn_jid, name=name, phone=pn))
        if contacts:
            self._emit_contacts(contacts)

    def _handle_message_event(self, _client, message) -> None:  # noqa: ANN001
        try:
            self._handle_message(message)
        except Exception as exc:  # noqa: BLE001 - jangan matikan event loop
            self._emit_error(f"gagal membaca pesan: {exc}")

    def _handle_message(self, message) -> None:  # noqa: ANN001
        from neonize.utils.jid import Jid2String

        info = message.Info
        source = info.MessageSource
        chat_jid = Jid2String(source.Chat)
        if self._is_ignored_jid(chat_jid):
            return

        content = self._extract_content(getattr(message, "Message", None))
        if not content.get("text") and not content.get("media_type"):
            return

        sender_jid = Jid2String(source.Sender) or chat_jid
        is_group = bool(source.IsGroup) or chat_jid.endswith("@g.us")
        from_me = bool(source.IsFromMe)

        timestamp = int(getattr(info, "Timestamp", 0) or 0)
        if timestamp > 10_000_000_000:  # milidetik
            timestamp //= 1000
        if timestamp <= 0:
            timestamp = int(time.time())

        push_name = str(getattr(info, "Pushname", "") or "")
        if not push_name:
            # VerifiedName bukan string, melainkan sub-pesan (VerifiedName).
            # Ambil nama bisnis terverifikasi dengan benar agar tidak bocor
            # dump proto "Certificate {...}" sebagai nama pengirim.
            verified_name = getattr(info, "VerifiedName", None)
            details = getattr(verified_name, "Details", None) if verified_name is not None else None
            if details is not None:
                push_name = str(getattr(details, "verifiedName", "") or "")

        # Nomor telepon pemilik chat, bila LID punya padanan JID telepon.
        phone = ""
        if not is_group:
            alt_jid = self._jid_str(
                getattr(source, "SenderAlt", None)
                if not from_me
                else getattr(source, "RecipientAlt", None)
            )
            if alt_jid.endswith("@s.whatsapp.net"):
                phone = jid_user(alt_jid)

        if from_me:
            sender_name = "Saya"
            chat_title = self._group_names.get(chat_jid, "") if is_group else ""
        elif is_group:
            # Nama yang disimpan di buku telepon menang atas nama profil.
            sender_name = (
                self._lookup_name(sender_jid) or push_name or jid_user(sender_jid)
            )
            chat_title = self._group_name(chat_jid)
        else:
            saved_name = self._lookup_name(chat_jid) or push_name
            sender_name = saved_name or jid_user(sender_jid)
            chat_title = saved_name

        self._emit_message(
            IncomingMessage(
                chat_jid=chat_jid,
                msg_id=str(getattr(info, "ID", "") or ""),
                sender_jid=sender_jid,
                sender_name=sender_name,
                timestamp=timestamp,
                from_me=from_me,
                is_group=is_group,
                chat_title=chat_title,
                phone=phone,
                **content,
            )
        )

    # -- nama kontak (LID -> nama/nomor) ------------------------------------

    def refresh_contacts(self, jids: list[str]) -> None:
        """Petakan JID ke nama yang disimpan di buku telepon WhatsApp.

        Membaca tabel whatsmeow_* langsung dari file sesi jauh lebih cepat
        daripada memanggil API per JID (bisa butuh detik per kontak). File
        dibuka read-only sehingga aman saat neonize sedang memakainya.
        """
        if self._client is None:
            return
        pending: list[str] = []
        with self._contact_lock:
            for jid in dict.fromkeys(jids or []):
                if not jid or jid.endswith("@g.us"):
                    continue
                if jid in self._contact_done or jid in self._contact_pending:
                    continue
                self._contact_pending.add(jid)
                pending.append(jid)
        if not pending:
            return
        threading.Thread(
            target=self._refresh_contacts_worker,
            args=(pending,),
            name=f"wa-contacts-{self.id}",
            daemon=True,
        ).start()

    def _refresh_contacts_worker(self, jids: list[str]) -> None:
        requested = list(jids)
        with self._contact_lock:
            jids = [jid for jid in requested if jid not in self._contact_done]
        if not jids:
            with self._contact_lock:
                self._contact_pending.difference_update(requested)
            return
        try:
            lid_map, saved, push = self._session_contacts()
            resolved: list[ContactInfo] = []
            for jid_str in jids:
                if jid_str.endswith("@lid"):
                    pn = lid_map.get(jid_user(jid_str), "")
                else:
                    pn = jid_user(jid_str) if jid_str.endswith("@s.whatsapp.net") else ""
                pn_jid = f"{pn}@s.whatsapp.net" if pn else ""
                name = (
                    saved.get(jid_str, "")
                    or (saved.get(pn_jid, "") if pn_jid else "")
                    or push.get(jid_str, "")
                    or (push.get(pn_jid, "") if pn_jid else "")
                )
                if not name and not pn:
                    continue
                with self._contact_lock:
                    self._contact_done.add(jid_str)
                resolved.append(ContactInfo(jid=jid_str, name=name, phone=pn))
                if pn_jid and pn_jid != jid_str:
                    resolved.append(ContactInfo(jid=pn_jid, name=name, phone=pn))
            if resolved:
                self._emit_contacts(resolved)
        except Exception as exc:  # noqa: BLE001 - jangan matikan thread lain
            # Nama kontak bersifat kosmetik; jangan ganggu pengguna dengan
            # dialog error. Cukup catat untuk diagnosis.
            print(
                f"[{self.id}] gagal membaca kontak: {exc}",
                file=sys.stderr,
            )
        finally:
            with self._contact_lock:
                self._contact_pending.difference_update(requested)

    def _session_contacts(self) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        """Baca whatsmeow_lid_map + whatsmeow_contacts dari file sesi.

        Mengembalikan (peta LID->nomor, nama tersimpan, nama profil). Nama
        tersimpan berasal dari buku telepon perangkat (full_name/first_name);
        nama profil (push_name) hanya dipakai bila kontak tidak disimpan,
        supaya judul chat sama dengan yang terlihat di WhatsApp.
        """
        path = self.session_path()
        if not path.exists():
            return {}, {}, {}
        # Koneksi biasa + query_only: mode=ro murni bisa gagal saat SQLite
        # perlu memulihkan journal/WAL milik neonize ("readonly database").
        db = sqlite3.connect(path, timeout=2)
        try:
            db.execute("PRAGMA query_only=ON")
            db.row_factory = sqlite3.Row
            lid_map = {
                str(row["lid"]): str(row["pn"])
                for row in db.execute("SELECT lid, pn FROM whatsmeow_lid_map")
                if row["lid"] and row["pn"]
            }
            saved: dict[str, str] = {}
            push: dict[str, str] = {}
            for row in db.execute(
                "SELECT their_jid, first_name, full_name, push_name, business_name "
                "FROM whatsmeow_contacts"
            ):
                jid = str(row["their_jid"] or "")
                if not jid:
                    continue
                saved_name = str(
                    row["full_name"] or row["first_name"] or ""
                ).strip()
                push_name = str(
                    row["business_name"] or row["push_name"] or ""
                ).strip()
                if saved_name and not is_number(saved_name):
                    saved[jid] = saved_name
                if push_name and not is_number(push_name):
                    push[jid] = push_name
            return lid_map, saved, push
        finally:
            db.close()

    def _contact_maps(self) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
        now = time.time()
        cached = self._contact_cache
        if cached is not None and now - cached[0] < 30:
            return cached[1], cached[2], cached[3]
        try:
            lid_map, saved, push = self._session_contacts()
        except Exception:  # noqa: BLE001 - cache lama lebih baik daripada gagal
            lid_map, saved, push = {}, {}, {}
        self._contact_cache = (now, lid_map, saved, push)
        return lid_map, saved, push

    def _lookup_name(self, jid: str) -> str:
        """Nama tersimpan untuk JID; fallback ke nama profil."""
        if not jid:
            return ""
        lid_map, saved, push = self._contact_maps()
        pn_user = lid_map.get(jid_user(jid), "") if jid.endswith("@lid") else ""
        pn_jid = f"{pn_user}@s.whatsapp.net" if pn_user else ""
        for table in (saved, push):
            name = table.get(jid, "")
            if not name and pn_jid:
                name = table.get(pn_jid, "")
            if name:
                return name
        return ""

    def _own_phone(self) -> str:
        digits = "".join(ch for ch in (self.config.id or "") if ch.isdigit())
        if digits.startswith("0"):
            digits = "62" + digits[1:]
        return digits

    def list_contacts(self) -> list[ContactInfo]:
        """Kontak dari buku telepon sesi, untuk dialog obrolan baru."""
        lid_map, saved, push = self._contact_maps()
        own = self._own_phone()
        by_jid: dict[str, ContactInfo] = {}
        for jid in set(saved) | set(push):
            if not jid.endswith("@s.whatsapp.net"):
                continue
            phone = jid_user(jid)
            if not phone or (own and phone == own):
                continue
            by_jid[jid] = ContactInfo(
                jid=jid,
                name=saved.get(jid, "") or push.get(jid, ""),
                phone=phone,
            )
        # Sebagian kontak hanya punya baris LID dengan nama tersimpan.
        for lid, pn in lid_map.items():
            pn_jid = f"{pn}@s.whatsapp.net"
            if pn_jid in by_jid or (own and pn == own):
                continue
            lid_jid = f"{lid}@lid"
            name = saved.get(lid_jid, "") or push.get(lid_jid, "")
            if name:
                by_jid[pn_jid] = ContactInfo(jid=pn_jid, name=name, phone=pn)
        return sorted(
            by_jid.values(),
            key=lambda item: (
                not bool(item.name),
                (item.name or item.phone or "").lower(),
            ),
        )

    # -- foto profil --------------------------------------------------------

    def refresh_avatars(self, jids: list[str]) -> None:
        """Ambil foto profil chat dari WhatsApp di thread latar belakang."""
        if self._client is None:
            return
        pending: list[str] = []
        with self._avatar_lock:
            for jid in dict.fromkeys(jids or []):
                if not _has_avatar(jid):
                    continue
                if jid in self._avatar_done or jid in self._avatar_pending:
                    continue
                self._avatar_pending.add(jid)
                pending.append(jid)
        if not pending:
            return
        threading.Thread(
            target=self._refresh_avatars_worker,
            args=(pending,),
            name=f"wa-avatars-{self.id}",
            daemon=True,
        ).start()

    def _refresh_avatars_worker(self, jids: list[str]) -> None:
        requested = list(jids)
        client = self._client
        if client is None:
            with self._avatar_lock:
                self._avatar_pending.difference_update(requested)
            return
        from neonize.utils.jid import build_jid

        results: list[AvatarInfo] = []
        try:
            for jid_str in jids:
                user, _, server = jid_str.partition("@")
                try:
                    info = client.get_profile_picture(build_jid(user, server))
                except Exception as exc:  # noqa: BLE001 - banyak chat tanpa foto
                    if "does not have a profile picture" in str(exc):
                        results.append(AvatarInfo(jid=jid_str))
                    # Kesalahan lain (timeout dsb) dibiarkan: cache lama tetap
                    # dipakai daripada foto hilang karena jaringan.
                    with self._avatar_lock:
                        self._avatar_done.add(jid_str)
                    continue
                url = str(getattr(info, "URL", "") or "")
                pic_id = str(getattr(info, "ID", "") or "")
                if not url:
                    results.append(AvatarInfo(jid=jid_str))
                    continue
                try:
                    data = _shrink_avatar(_download_avatar(url))
                except Exception:  # noqa: BLE001 - jangan gagalkan thread
                    data = b""
                if data:
                    results.append(AvatarInfo(jid=jid_str, pic_id=pic_id, data=data))
                with self._avatar_lock:
                    self._avatar_done.add(jid_str)
            if results:
                self._emit_avatars(results)
        finally:
            with self._avatar_lock:
                self._avatar_pending.difference_update(requested)

    @staticmethod
    def _has(message, field: str) -> bool:  # noqa: ANN001
        """Apakah field singular benar-benar diset pada protobuf.

        Implementasi protobuf modern (upb) mengembalikan instance kosong,
        bukan ``None``, untuk field message yang belum diset. Akibatnya
        pemeriksaan ``getattr(msg, field, None) is not None`` selalu benar dan
        membuat pesan teks ikut terdeteksi sebagai media. ``HasField`` adalah
        cara resmi untuk menguji kehadiran field.
        """
        try:
            return bool(message.HasField(field))
        except (ValueError, AttributeError):
            value = getattr(message, field, None)
            if value is None:
                return False
            try:
                return value.ByteSize() > 0
            except (AttributeError, TypeError):
                return bool(value)

    @classmethod
    def _unwrap(cls, message):  # noqa: ANN001, ANN205
        """Buka pembungkus ephemeral/view-once/document-with-caption."""
        seen = 0
        while message is not None and seen < 6:
            seen += 1
            inner = None
            for wrapper in (
                "ephemeralMessage",
                "viewOnceMessage",
                "viewOnceMessageV2",
                "viewOnceMessageV2Extension",
                "documentWithCaptionMessage",
                "editedMessage",
            ):
                if not cls._has(message, wrapper):
                    continue
                value = getattr(message, wrapper)
                if cls._has(value, "message"):
                    inner = value.message
                    break
            if inner is None:
                return message
            message = inner
        return message

    @classmethod
    def _extract_content(cls, message) -> dict:  # noqa: ANN001
        """Ambil teks/media dari protobuf pesan WhatsApp."""
        content: dict = {
            "text": "",
            "media_type": "",
            "media_mime": "",
            "media_name": "",
            "media_size": 0,
            "media_seconds": 0,
            "media_thumb": b"",
            "media_source": None,
        }
        message = cls._unwrap(message)
        if message is None:
            return content

        text = str(getattr(message, "conversation", "") or "")
        if text:
            content["text"] = text
            return content

        if cls._has(message, "extendedTextMessage"):
            extended = message.extendedTextMessage
            text = str(getattr(extended, "text", "") or "")
            if text:
                content["text"] = text
                return content

        if cls._has(message, "imageMessage"):
            image = message.imageMessage
            content.update(
                text=str(getattr(image, "caption", "") or ""),
                media_type="image",
                media_mime=str(getattr(image, "mimetype", "") or "image/jpeg"),
                media_size=int(getattr(image, "fileLength", 0) or 0),
                media_thumb=bytes(getattr(image, "JPEGThumbnail", b"") or b""),
                media_source=message,
            )
            return content

        if cls._has(message, "videoMessage"):
            video = message.videoMessage
            content.update(
                text=str(getattr(video, "caption", "") or ""),
                media_type="video",
                media_mime=str(getattr(video, "mimetype", "") or "video/mp4"),
                media_size=int(getattr(video, "fileLength", 0) or 0),
                media_seconds=int(getattr(video, "seconds", 0) or 0),
                media_thumb=bytes(getattr(video, "JPEGThumbnail", b"") or b""),
                media_source=message,
            )
            return content

        if cls._has(message, "audioMessage"):
            audio = message.audioMessage
            content.update(
                media_type="audio",
                media_mime=str(getattr(audio, "mimetype", "") or "audio/ogg"),
                media_size=int(getattr(audio, "fileLength", 0) or 0),
                media_seconds=int(getattr(audio, "seconds", 0) or 0),
                media_name="Pesan suara" if getattr(audio, "PTT", False) else "Audio",
                media_source=message,
            )
            return content

        if cls._has(message, "documentMessage"):
            document = message.documentMessage
            content.update(
                text=str(getattr(document, "caption", "") or ""),
                media_type="document",
                media_mime=str(getattr(document, "mimetype", "") or ""),
                media_name=str(
                    getattr(document, "fileName", "")
                    or getattr(document, "title", "")
                    or "Dokumen"
                ),
                media_size=int(getattr(document, "fileLength", 0) or 0),
                media_thumb=bytes(getattr(document, "JPEGThumbnail", b"") or b""),
                media_source=message,
            )
            return content

        if cls._has(message, "stickerMessage"):
            sticker = message.stickerMessage
            content.update(
                media_type="sticker",
                media_mime=str(getattr(sticker, "mimetype", "") or "image/webp"),
                media_size=int(getattr(sticker, "fileLength", 0) or 0),
                media_thumb=bytes(getattr(sticker, "pngThumbnail", b"") or b""),
                media_source=message,
            )
            return content

        if cls._has(message, "locationMessage"):
            location = message.locationMessage
            lat = float(getattr(location, "degreesLatitude", 0) or 0)
            lon = float(getattr(location, "degreesLongitude", 0) or 0)
            name = str(
                getattr(location, "name", "")
                or getattr(location, "address", "")
                or ""
            )
            content.update(
                text=name or "Lokasi",
                media_type="location",
                media_name=f"{lat:.6f},{lon:.6f}",
                media_thumb=bytes(getattr(location, "JPEGThumbnail", b"") or b""),
            )
            return content

        if cls._has(message, "liveLocationMessage"):
            live = message.liveLocationMessage
            lat = float(getattr(live, "degreesLatitude", 0) or 0)
            lon = float(getattr(live, "degreesLongitude", 0) or 0)
            content.update(
                text="Lokasi langsung",
                media_type="location",
                media_name=f"{lat:.6f},{lon:.6f}",
            )
            return content

        if cls._has(message, "contactMessage"):
            contact = message.contactMessage
            content.update(
                text=str(getattr(contact, "displayName", "") or "Kontak"),
                media_type="contact",
                media_name=str(getattr(contact, "displayName", "") or ""),
            )
            return content

        # Pesan interaktif/tombol dari akun bisnis: ambil teksnya supaya tidak
        # salah dikenali sebagai media dan isinya tidak hilang.
        interactive = (
            ("buttonsMessage", lambda m: str(
                getattr(m.buttonsMessage, "contentText", "")
                or getattr(m.buttonsMessage, "text", "")
                or ""
            )),
            ("listMessage", lambda m: str(
                getattr(m.listMessage, "description", "")
                or getattr(m.listMessage, "title", "")
                or ""
            )),
            ("interactiveMessage", lambda m: str(
                getattr(getattr(m.interactiveMessage, "body", None), "text", "") or ""
            )),
            ("buttonsResponseMessage", lambda m: str(
                getattr(m.buttonsResponseMessage, "selectedDisplayText", "") or ""
            )),
            ("listResponseMessage", lambda m: str(
                getattr(m.listResponseMessage, "title", "") or ""
            )),
            ("templateButtonReplyMessage", lambda m: str(
                getattr(m.templateButtonReplyMessage, "selectedDisplayText", "") or ""
            )),
            ("productMessage", lambda m: str(getattr(m.productMessage, "body", "") or "")),
            ("orderMessage", lambda m: str(
                getattr(m.orderMessage, "message", "")
                or getattr(m.orderMessage, "orderTitle", "")
                or ""
            )),
            ("eventMessage", lambda m: str(getattr(m.eventMessage, "name", "") or "")),
            ("pollCreationMessage", lambda m: (
                f"\U0001f4ca {getattr(m.pollCreationMessage, 'name', '')}"
                if getattr(m.pollCreationMessage, "name", "") else ""
            )),
        )
        for field, extract in interactive:
            if cls._has(message, field):
                text = extract(message)
                if text:
                    content["text"] = text
                    return content

        if cls._has(message, "reactionMessage"):
            emoji = str(getattr(message.reactionMessage, "text", "") or "")
            if emoji:
                content["text"] = f"{emoji} (reaksi)"
                return content

        if cls._has(message, "protocolMessage") and int(
            getattr(message.protocolMessage, "type", 0) or 0
        ) == 0:
            content["media_type"] = "revoked"
            content["text"] = "Pesan ini telah dihapus"
        return content

    # -- riwayat awal (history sync) ---------------------------------------

    @staticmethod
    def _jid_str(jid) -> str:  # noqa: ANN001
        """JID proto -> string ("628...@s.whatsapp.net"), atau "" bila kosong."""
        if jid is None:
            return ""
        try:
            from neonize.utils.jid import Jid2String

            return str(Jid2String(jid) or "")
        except Exception:  # noqa: BLE001 - JID opsional
            return ""

    @staticmethod
    def _is_ignored_jid(chat_jid: str) -> bool:
        """True untuk JID yang bukan percakapan biasa (status/siaran/channel)."""
        if not chat_jid:
            return True
        if chat_jid == "status@broadcast":
            return True
        return chat_jid.endswith(("@broadcast", "@newsletter"))

    def _handle_history_event(self, _client, event) -> None:  # noqa: ANN001
        try:
            conversations, contacts = self._parse_history(event)
        except Exception as exc:  # noqa: BLE001 - jangan matikan event loop
            self._emit_error(f"gagal membaca riwayat: {exc}")
            return
        # Kontak dikirim lebih dulu supaya judul percakapan sudah punya nama
        # saat bongkah riwayat yang sama menambahkan percakapan baru.
        self._emit_contacts(contacts)
        if conversations:
            self._emit_history(conversations)

    def _parse_history(self, event) -> tuple[list[HistoryConversation], list[ContactInfo]]:  # noqa: ANN001
        """Ubah HistorySyncEv menjadi (daftar percakapan, daftar kontak).

        WhatsApp mengirim banyak entri ``@lid`` kosong saat sync awal; entri
        yang tidak punya timestamp maupun pesan dibuang agar daftar chat tidak
        berisi baris tanpa teks. Nama diambil dari ``pushnames`` dan
        ``inlineContacts`` supaya judul tidak menampilkan angka LID mentah.
        """
        conversations: list[HistoryConversation] = []
        data = getattr(event, "Data", None)
        if data is None:
            return conversations, []

        # INITIAL_STATUS_V3 (1) berisi status, bukan percakapan.
        if int(getattr(data, "syncType", 0) or 0) == 1:
            return conversations, []

        name_by_jid: dict[str, str] = {}
        push_by_jid: dict[str, str] = {}
        phone_by_jid: dict[str, str] = {}

        def learn_name(target: dict[str, str], jid: str, name: str) -> None:
            name = (name or "").strip()
            if jid and name and not is_number(name):
                target.setdefault(jid, name)

        # pushnames adalah nama profil; inlineContacts adalah nama yang
        # disimpan di buku telepon perangkat. Yang tersimpan harus menang.
        for entry in getattr(data, "pushnames", []) or []:
            learn_name(
                push_by_jid,
                str(getattr(entry, "ID", "") or ""),
                str(getattr(entry, "pushname", "") or ""),
            )

        for entry in getattr(data, "inlineContacts", []) or []:
            pn_jid = str(getattr(entry, "pnJID", "") or "")
            lid_jid = str(getattr(entry, "lidJID", "") or "")
            name = str(getattr(entry, "fullName", "") or "").strip()
            if not name:
                name = str(getattr(entry, "firstName", "") or "")
            phone = jid_user(pn_jid) if pn_jid.endswith("@s.whatsapp.net") else ""
            for jid in (pn_jid, lid_jid):
                if not jid:
                    continue
                learn_name(name_by_jid, jid, name)
                if phone:
                    phone_by_jid.setdefault(jid, phone)

        for entry in getattr(data, "phoneNumberToLidMappings", []) or []:
            pn_jid = str(getattr(entry, "pnJID", "") or "")
            lid_jid = str(getattr(entry, "lidJID", "") or "")
            phone = jid_user(pn_jid) if pn_jid.endswith("@s.whatsapp.net") else ""
            if lid_jid and phone:
                phone_by_jid.setdefault(lid_jid, phone)

        for conv in getattr(data, "conversations", []) or []:
            chat_jid = str(getattr(conv, "ID", "") or "")
            if self._is_ignored_jid(chat_jid):
                continue
            if bool(getattr(conv, "terminated", False)):
                continue  # thread lama yang sudah tidak dipakai
            is_group = chat_jid.endswith("@g.us")

            pn_jid = str(getattr(conv, "pnJID", "") or "")
            lid_jid = str(getattr(conv, "lidJID", "") or "")
            phone = ""
            if pn_jid.endswith("@s.whatsapp.net"):
                phone = jid_user(pn_jid)
                if lid_jid:
                    phone_by_jid.setdefault(lid_jid, phone)
            elif not is_group:
                phone = phone_by_jid.get(chat_jid, "")

            timestamp = int(getattr(conv, "lastMsgTimestamp", 0) or 0)
            if timestamp <= 0:
                timestamp = int(getattr(conv, "conversationTimestamp", 0) or 0)
            if timestamp > 10_000_000_000:  # milidetik
                timestamp //= 1000

            messages: list[IncomingMessage] = []
            for order, entry in enumerate(getattr(conv, "messages", []) or []):
                info = getattr(entry, "message", None)
                if info is None:
                    continue
                content = self._extract_content(getattr(info, "message", None))
                if not content.get("text") and not content.get("media_type"):
                    continue
                key = getattr(info, "key", None)
                msg_ts = int(getattr(info, "messageTimestamp", 0) or 0)
                if msg_ts > 10_000_000_000:
                    msg_ts //= 1000
                if msg_ts <= 0:
                    msg_ts = timestamp
                from_me = bool(getattr(key, "fromMe", False)) if key is not None else False
                sender_jid = chat_jid
                msg_id = ""
                if key is not None:
                    sender_jid = str(
                        getattr(key, "participant", "") or getattr(key, "remoteJID", "") or chat_jid
                    )
                    msg_id = str(getattr(key, "ID", "") or "")
                if not msg_id:
                    msg_id = f"hist-{chat_jid}-{msg_ts}-{order}"
                push_name = str(getattr(info, "pushName", "") or "")
                if from_me:
                    sender_name = "Saya"
                else:
                    sender_name = (
                        name_by_jid.get(sender_jid, "")
                        or push_by_jid.get(sender_jid, "")
                        or push_name
                        or jid_user(sender_jid)
                    )
                messages.append(
                    IncomingMessage(
                        chat_jid=chat_jid,
                        msg_id=msg_id,
                        sender_jid=sender_jid,
                        sender_name=sender_name,
                        timestamp=msg_ts,
                        from_me=from_me,
                        is_group=is_group,
                        chat_title="",
                        phone=phone if not is_group and not from_me else "",
                        **content,
                    )
                )

            if not messages and timestamp <= 0:
                continue  # entri @lid hantu tanpa isi
            if timestamp <= 0 and messages:
                timestamp = max(message.timestamp for message in messages)

            title = ""
            if not is_group:
                # Nama dari buku telepon perangkat lebih dipercaya daripada
                # displayName (yang bisa berisi nama profil).
                for key_jid in (lid_jid, pn_jid, chat_jid):
                    if not key_jid:
                        continue
                    name = name_by_jid.get(key_jid, "")
                    if name:
                        title = name
                        break
            if not title:
                title = str(
                    getattr(conv, "displayName", "") or getattr(conv, "name", "") or ""
                ).strip()
            if title and is_number(title):
                title = ""
            if not title:
                for key_jid in (lid_jid, pn_jid, chat_jid):
                    name = push_by_jid.get(key_jid) if key_jid else ""
                    if name:
                        title = name
                        break
            if not title and phone:
                title = phone

            conversations.append(
                HistoryConversation(
                    chat_jid=chat_jid,
                    title=title,
                    timestamp=timestamp,
                    unread=max(0, int(getattr(conv, "unreadCount", 0) or 0)),
                    is_group=is_group,
                    messages=messages,
                    phone=phone,
                )
            )

        contacts: list[ContactInfo] = []
        seen: set[str] = set()
        for jid in (
            list(name_by_jid)
            + [j for j in push_by_jid if j not in name_by_jid]
            + [j for j in phone_by_jid if j not in name_by_jid and j not in push_by_jid]
        ):
            if jid in seen:
                continue
            seen.add(jid)
            name = name_by_jid.get(jid, "") or push_by_jid.get(jid, "")
            phone = phone_by_jid.get(jid, "")
            if not name and not phone:
                continue
            contacts.append(ContactInfo(jid=jid, name=name, phone=phone))

        return conversations, contacts

    # -- nama grup ----------------------------------------------------------

    def _group_name(self, chat_jid: str) -> str:
        name = self._group_names.get(chat_jid)
        if name is not None:
            return name
        if chat_jid not in self._group_pending:
            self._group_pending.add(chat_jid)
            threading.Thread(
                target=self._fetch_group_name,
                args=(chat_jid,),
                name=f"wa-group-{self.id}",
                daemon=True,
            ).start()
        return ""

    def _fetch_group_name(self, chat_jid: str) -> None:
        client = self._client
        if client is None:
            self._group_pending.discard(chat_jid)
            return
        try:
            from neonize.proto.Neonize_pb2 import JID

            user, _, server = chat_jid.partition("@")
            info = client.get_group_info(JID(User=user, Server=server, IsEmpty=False))
            name = str(getattr(info, "GroupName", "") or "")
        except Exception:  # noqa: BLE001 - nama grup opsional
            return
        finally:
            self._group_pending.discard(chat_jid)
        if name:
            self._group_names[chat_jid] = name
            self._emit_chat_title(chat_jid, name)

    # -- media --------------------------------------------------------------

    def queue_media(self, messages: list[IncomingMessage]) -> None:
        """Antrekan unduhan media; satu pekerja berurutan per akun."""
        queued = 0
        for message in messages or []:
            source = getattr(message, "media_source", None)
            if source is None or not getattr(message, "media_type", ""):
                continue
            if not message.chat_jid or not message.msg_id:
                continue
            # Batas ukuran: video besar bisa memakan ratusan MB. Thumbnail
            # tetap ditampilkan, isi penuh dilewati.
            if message.media_size > 30 * 1024 * 1024:
                continue
            with self._media_lock:
                if (
                    message.msg_id in self._media_done
                    or message.msg_id in self._media_queued
                ):
                    continue
                self._media_queued.add(message.msg_id)
            self._media_queue.put(message)
            queued += 1
        if not queued:
            return
        with self._media_lock:
            worker = self._media_worker
            if worker is None or not worker.is_alive():
                self._media_worker = threading.Thread(
                    target=self._media_worker_run,
                    name=f"wa-media-{self.id}",
                    daemon=True,
                )
                self._media_worker.start()

    def _media_worker_run(self) -> None:
        while not self._stop.is_set():
            try:
                message = self._media_queue.get(timeout=1.0)
            except queue_module.Empty:
                if self._media_queue.empty():
                    with self._media_lock:
                        self._media_worker = None
                    return
                continue
            msg_id = message.msg_id
            client = self._client
            if client is None:
                self._media_forget(msg_id)
                continue
            try:
                data = client.download_any(message.media_source)
            except Exception as exc:  # noqa: BLE001 - media bisa kedaluwarsa
                print(
                    f"[{self.id}] gagal mengunduh media {msg_id}: {exc}",
                    file=sys.stderr,
                )
                self._media_forget(msg_id)
                continue
            if not data:
                print(
                    f"[{self.id}] media {msg_id} kosong (mungkin kedaluwarsa)",
                    file=sys.stderr,
                )
                self._media_forget(msg_id)
                continue
            try:
                path, thumb = save_incoming(
                    self.id,
                    msg_id,
                    bytes(data),
                    mime=message.media_mime,
                    name=message.media_name,
                    kind=message.media_type,
                    thumb=message.media_thumb,
                )
            except Exception as exc:  # noqa: BLE001 - jangan matikan pekerja
                self._emit_error(f"gagal menyimpan media: {exc}")
                self._media_forget(msg_id)
                continue
            with self._media_lock:
                self._media_queued.discard(msg_id)
                self._media_done.add(msg_id)
            self._emit_media(
                [
                    MediaReady(
                        chat_jid=message.chat_jid,
                        msg_id=msg_id,
                        path=path,
                        thumb=thumb,
                        mime=message.media_mime,
                        name=message.media_name,
                        size=message.media_size,
                        seconds=message.media_seconds,
                    )
                ]
            )

    def _media_forget(self, msg_id: str) -> None:
        """Izinkan percobaan unduh ulang pesan ini di lain waktu."""
        with self._media_lock:
            self._media_queued.discard(msg_id)

    def retry_media(self, rows) -> None:  # noqa: ANN001
        """Unduh ulang media dari protobuf yang tersimpan di database.

        ``media_source`` hanya hidup selama proses berjalan; setelah aplikasi
        dibuka lagi, protobuf yang tersimpan (``media_proto``) dipakai untuk
        memulihkan unduhan yang belum selesai.
        """
        from neonize.proto.waE2E.WAWebProtobufsE2E_pb2 import Message as WAProto

        messages: list[IncomingMessage] = []
        for row in rows or []:
            proto_bytes = row["media_proto"]
            if not proto_bytes:
                continue
            try:
                proto = WAProto()
                proto.ParseFromString(bytes(proto_bytes))
            except Exception:  # noqa: BLE001 - proto rusak dilewati
                continue
            messages.append(
                IncomingMessage(
                    chat_jid=row["chat_jid"],
                    msg_id=row["msg_id"],
                    sender_jid=row["sender_jid"],
                    sender_name=row["sender_name"],
                    text=row["text"],
                    timestamp=int(row["timestamp"]),
                    from_me=bool(row["from_me"]),
                    media_type=row["media_type"],
                    media_mime=row["media_mime"],
                    media_name=row["media_name"],
                    media_size=int(row["media_size"]),
                    media_seconds=int(row["media_seconds"]),
                    media_source=proto,
                )
            )
        if messages:
            self.queue_media(messages)

    # -- pengiriman ---------------------------------------------------------

    def send_text(self, chat_jid: str, text: str) -> None:
        client = self._client
        if client is None:
            raise RuntimeError("akun belum terhubung")
        client.send_message(chat_jid, text)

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
        client = self._client
        if client is None:
            raise RuntimeError("akun belum terhubung")
        kind = kind or guess_kind(mime or mimetypes.guess_type(path)[0] or "", name or path)
        if kind in {"image", "sticker"}:
            client.send_image(chat_jid, path, caption or None)
        elif kind == "video":
            client.send_video(chat_jid, path, caption or None)
        elif kind == "audio":
            client.send_audio(chat_jid, path)
        else:
            client.send_document(
                chat_jid,
                path,
                caption or None,
                filename=name or Path(path).name,
                mimetype=mime or None,
            )


def _has_avatar(jid: str) -> bool:
    """Hanya chat biasa/grup yang punya foto profil.

    Status dan newsletter tidak punya; menanyakannya bisa menggantung lama.
    """
    if not jid or "@" not in jid:
        return False
    server = jid.rsplit("@", 1)[-1]
    return server not in {"broadcast", "newsletter", "call"}


def _download_avatar(url: str, limit: int = 4_000_000) -> bytes:
    request = urllib.request.Request(url, headers={"User-Agent": "Wachat"})
    with urllib.request.urlopen(request, timeout=15) as response:
        data = response.read(limit + 1)
    if not data or len(data) > limit:
        return b""
    return data


def _shrink_avatar(data: bytes, size: int = 128) -> bytes:
    """Perkecil foto profil sebelum disimpan.

    Foto WhatsApp biasanya 640x640. Menyimpannya utuh membuat puluhan MB
    tekstur di memori untuk daftar chat yang avatarnya cuma 40 px. Bila
    GdkPixbuf tidak tersedia, foto asli dipakai apa adanya.
    """
    if not data:
        return data
    try:
        import gi

        gi.require_version("GdkPixbuf", "2.0")
        from gi.repository import GdkPixbuf

        loader = GdkPixbuf.PixbufLoader()
        loader.write(data)
        loader.close()
        pixbuf = loader.get_pixbuf()
        if pixbuf is None:
            return data
        width, height = pixbuf.get_width(), pixbuf.get_height()
        if max(width, height) <= size:
            return data
        scale = size / max(width, height)
        scaled = pixbuf.scale_simple(
            max(1, round(width * scale)),
            max(1, round(height * scale)),
            GdkPixbuf.InterpType.BILINEAR,
        )
        if scaled is None:
            return data
        ok, buffer = scaled.save_to_bufferv("png", [], [])
        return bytes(buffer) if ok and buffer else data
    except Exception:  # noqa: BLE001 - foto asli lebih baik daripada gagal
        return data
