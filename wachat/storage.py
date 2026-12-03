"""Penyimpanan SQLite: satu database untuk semua akun.

Semua tabel menyimpan kolom account_id, sehingga percakapan dari akun
berbeda tetap terpisah meskipun JID-nya sama.
"""

from __future__ import annotations

import sqlite3
import threading
from pathlib import Path
from typing import Any

SCHEMA = """
CREATE TABLE IF NOT EXISTS accounts (
    id    TEXT PRIMARY KEY,
    kind  TEXT NOT NULL,
    label TEXT NOT NULL,
    color TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS conversations (
    account_id   TEXT NOT NULL,
    chat_jid     TEXT NOT NULL,
    title        TEXT NOT NULL DEFAULT '',
    is_group     INTEGER NOT NULL DEFAULT 0,
    last_ts      INTEGER NOT NULL DEFAULT 0,
    last_snippet TEXT NOT NULL DEFAULT '',
    unread       INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, chat_jid)
);

CREATE TABLE IF NOT EXISTS messages (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id  TEXT NOT NULL,
    chat_jid    TEXT NOT NULL,
    msg_id      TEXT NOT NULL,
    sender_jid  TEXT NOT NULL DEFAULT '',
    sender_name TEXT NOT NULL DEFAULT '',
    text        TEXT NOT NULL DEFAULT '',
    timestamp   INTEGER NOT NULL,
    from_me     INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'sent',
    media_type  TEXT NOT NULL DEFAULT '',
    media_path  TEXT NOT NULL DEFAULT '',
    media_thumb TEXT NOT NULL DEFAULT '',
    media_mime  TEXT NOT NULL DEFAULT '',
    media_name  TEXT NOT NULL DEFAULT '',
    media_size  INTEGER NOT NULL DEFAULT 0,
    media_seconds INTEGER NOT NULL DEFAULT 0,
    media_thumb_data BLOB
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_unique
    ON messages (account_id, msg_id);
CREATE INDEX IF NOT EXISTS idx_messages_chat
    ON messages (account_id, chat_jid, timestamp);

-- Nama & nomor kontak hasil history sync / pesan masuk. Dipakai supaya
-- judul percakapan tidak lagi menampilkan angka LID mentah, juga setelah
-- aplikasi dibuka ulang.
CREATE TABLE IF NOT EXISTS contacts (
    account_id TEXT NOT NULL,
    jid        TEXT NOT NULL,
    name       TEXT NOT NULL DEFAULT '',
    phone      TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (account_id, jid)
);

-- Foto profil WhatsApp per chat, disimpan agar langsung tampil saat aplikasi
-- dibuka lagi tanpa menunggu jaringan. pic_id dipakai untuk tahu kapan foto
-- berubah.
CREATE TABLE IF NOT EXISTS avatars (
    account_id TEXT NOT NULL,
    jid        TEXT NOT NULL,
    pic_id     TEXT NOT NULL DEFAULT '',
    data       BLOB NOT NULL,
    PRIMARY KEY (account_id, jid)
);
"""

MESSAGE_COLUMNS = {
    "media_type": "TEXT NOT NULL DEFAULT ''",
    "media_path": "TEXT NOT NULL DEFAULT ''",
    "media_thumb": "TEXT NOT NULL DEFAULT ''",
    "media_mime": "TEXT NOT NULL DEFAULT ''",
    "media_name": "TEXT NOT NULL DEFAULT ''",
    "media_size": "INTEGER NOT NULL DEFAULT 0",
    "media_seconds": "INTEGER NOT NULL DEFAULT 0",
    "media_thumb_data": "BLOB",
    # Protobuf pesan asli (waE2E.Message) yang dibutuhkan untuk mengunduh isi
    # media setelah aplikasi dibuka ulang. Tanpa ini, media yang belum sempat
    # terunduh saat pesan masuk tidak akan pernah bisa diambil lagi.
    "media_proto": "BLOB",
}


class Storage:
    def __init__(self, path: str | Path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._db = sqlite3.connect(self.path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        with self._lock:
            self._db.execute("PRAGMA journal_mode=WAL")
            self._db.execute("PRAGMA synchronous=NORMAL")
            self._db.executescript(SCHEMA)
            self._migrate()
            self._db.commit()

    def _migrate(self) -> None:
        """Tambahkan kolom media pada database lama tanpa kehilangan data."""
        existing = {
            row[1] for row in self._db.execute("PRAGMA table_info(messages)")
        }
        for name, declaration in MESSAGE_COLUMNS.items():
            if name not in existing:
                self._db.execute(
                    f"ALTER TABLE messages ADD COLUMN {name} {declaration}"
                )

    def close(self) -> None:
        with self._lock:
            self._db.close()

    # -- akun ---------------------------------------------------------------

    def upsert_account(self, account_id: str, kind: str, label: str, color: str) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO accounts (id, kind, label, color) VALUES (?, ?, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET kind=excluded.kind, "
                "label=excluded.label, color=excluded.color",
                (account_id, kind, label, color),
            )
            self._db.commit()

    # -- percakapan ---------------------------------------------------------

    def upsert_conversation(
        self,
        account_id: str,
        chat_jid: str,
        *,
        title: str,
        is_group: bool,
        last_ts: int,
        last_snippet: str,
        unread: int,
    ) -> None:
        with self._lock:
            self._db.execute(
                "INSERT INTO conversations "
                "(account_id, chat_jid, title, is_group, last_ts, last_snippet, unread) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(account_id, chat_jid) DO UPDATE SET "
                "title=excluded.title, is_group=excluded.is_group, "
                "last_ts=excluded.last_ts, last_snippet=excluded.last_snippet, "
                "unread=excluded.unread",
                (account_id, chat_jid, title, int(is_group), last_ts, last_snippet, unread),
            )
            self._db.commit()

    def mark_read(self, account_id: str, chat_jid: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE conversations SET unread = 0 WHERE account_id = ? AND chat_jid = ?",
                (account_id, chat_jid),
            )
            self._db.commit()

    def load_conversations(self) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._db.execute(
                    "SELECT * FROM conversations ORDER BY last_ts DESC"
                ).fetchall()
            )

    def refresh_conversation_snippets(
        self, values: dict[tuple[str, str], tuple[str, int]]
    ) -> None:
        """Perbarui cuplikan/waktu percakapan agar cocok dengan pesan nyata."""
        with self._lock:
            for (account_id, chat_jid), (snippet, timestamp) in values.items():
                self._db.execute(
                    "UPDATE conversations SET last_snippet = ?, last_ts = ? "
                    "WHERE account_id = ? AND chat_jid = ?",
                    (snippet, int(timestamp or 0), account_id, chat_jid),
                )
            self._db.commit()

    def prune_ignored_conversations(self) -> int:
        """Hapus percakapan status/siaran/channel yang tidak boleh tampil.

        Status WhatsApp (``status@broadcast``) dan channel (``@newsletter``)
        adalah siaran sekali lihat tanpa balasan, bukan obrolan. Baris lama
        yang sempat tersimpan dibersihkan agar daftar chat tidak tercemar.
        """
        # (klausa WHERE, nilai) untuk tiap pola yang harus dibuang.
        targets = (
            ("chat_jid = ?", "status@broadcast"),
            ("chat_jid LIKE ?", "%@broadcast"),
            ("chat_jid LIKE ?", "%@newsletter"),
        )
        with self._lock:
            total = 0
            for where, value in targets:
                for table in ("messages", "conversations"):
                    cur = self._db.execute(
                        f"DELETE FROM {table} WHERE {where}", (value,)
                    )
                    total += max(0, cur.rowcount)
            self._db.commit()
            return total

    def pending_media(self, account_id: str, limit: int = 50) -> list[sqlite3.Row]:
        """Media yang belum terunduh tapi protobuf-nya masih tersimpan.

        Dipakai untuk mengunduh ulang media setelah aplikasi dibuka lagi:
        ``media_source`` hanya hidup selama proses berjalan, jadi protobuf
        pesan asli (``media_proto``) adalah satu-satunya cara memulihkannya.
        """
        with self._lock:
            return list(
                self._db.execute(
                    "SELECT * FROM messages "
                    "WHERE account_id = ? AND media_type <> '' "
                    "  AND (media_path IS NULL OR media_path = '') "
                    "  AND media_proto IS NOT NULL "
                    "ORDER BY timestamp DESC LIMIT ?",
                    (account_id, limit),
                ).fetchall()
            )

    def prune_empty_conversations(self) -> int:
        """Hapus percakapan tanpa isi (tanpa timestamp dan tanpa pesan).

        WhatsApp ikut mengirim entri percakapan ``@lid`` kosong di history
        sync; entri itu tidak punya isi sama sekali dan hanya membuat daftar
        chat berisi baris tanpa teks. Mengembalikan jumlah baris yang dibuang.
        """
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM conversations "
                "WHERE last_ts <= 0 AND NOT EXISTS ("
                "  SELECT 1 FROM messages m "
                "  WHERE m.account_id = conversations.account_id "
                "    AND m.chat_jid = conversations.chat_jid)"
            )
            self._db.commit()
            return max(0, cur.rowcount)

    # -- kontak -------------------------------------------------------------

    def upsert_contact(
        self, account_id: str, jid: str, *, name: str = "", phone: str = ""
    ) -> None:
        """Simpan nama/nomor kontak; nilai kosong tidak menimpa yang lama."""
        if not jid:
            return
        with self._lock:
            self._db.execute(
                "INSERT INTO contacts (account_id, jid, name, phone) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(account_id, jid) DO UPDATE SET "
                "name=CASE WHEN excluded.name <> '' THEN excluded.name "
                "          ELSE contacts.name END, "
                "phone=CASE WHEN excluded.phone <> '' THEN excluded.phone "
                "          ELSE contacts.phone END",
                (account_id, jid, name, phone),
            )
            self._db.commit()

    def upsert_contacts(self, account_id: str, contacts) -> None:
        """Simpan banyak kontak dalam satu transaksi (mis. hasil history)."""
        rows = [
            (account_id, contact.jid, contact.name or "", contact.phone or "")
            for contact in contacts
            if getattr(contact, "jid", "")
        ]
        if not rows:
            return
        with self._lock:
            self._db.executemany(
                "INSERT INTO contacts (account_id, jid, name, phone) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(account_id, jid) DO UPDATE SET "
                "name=CASE WHEN excluded.name <> '' THEN excluded.name "
                "          ELSE contacts.name END, "
                "phone=CASE WHEN excluded.phone <> '' THEN excluded.phone "
                "          ELSE contacts.phone END",
                rows,
            )
            self._db.commit()

    def load_contacts(self) -> list[sqlite3.Row]:
        with self._lock:
            return list(self._db.execute("SELECT * FROM contacts").fetchall())

    # -- foto profil --------------------------------------------------------

    def save_avatar(
        self, account_id: str, jid: str, pic_id: str, data: bytes
    ) -> None:
        if not jid or not data:
            return
        with self._lock:
            self._db.execute(
                "INSERT INTO avatars (account_id, jid, pic_id, data) "
                "VALUES (?, ?, ?, ?) "
                "ON CONFLICT(account_id, jid) DO UPDATE SET "
                "pic_id=excluded.pic_id, data=excluded.data",
                (account_id, jid, pic_id or "", sqlite3.Binary(data)),
            )
            self._db.commit()

    def delete_avatar(self, account_id: str, jid: str) -> None:
        with self._lock:
            self._db.execute(
                "DELETE FROM avatars WHERE account_id = ? AND jid = ?",
                (account_id, jid),
            )
            self._db.commit()

    def load_avatars(self) -> list[sqlite3.Row]:
        with self._lock:
            return list(
                self._db.execute(
                    "SELECT account_id, jid, pic_id, data FROM avatars"
                ).fetchall()
            )

    # -- pesan --------------------------------------------------------------

    def add_message(
        self,
        *,
        account_id: str,
        chat_jid: str,
        msg_id: str,
        sender_jid: str,
        sender_name: str,
        text: str,
        timestamp: int,
        from_me: bool,
        status: str = "sent",
        media_type: str = "",
        media_path: str = "",
        media_thumb: str = "",
        media_mime: str = "",
        media_name: str = "",
        media_size: int = 0,
        media_seconds: int = 0,
        media_thumb_data: bytes | None = None,
        media_proto: bytes | None = None,
    ) -> bool:
        """Simpan pesan. False jika msg_id sudah ada (deduplikasi)."""
        with self._lock:
            cur = self._db.execute(
                "INSERT OR IGNORE INTO messages "
                "(account_id, chat_jid, msg_id, sender_jid, sender_name, text, "
                " timestamp, from_me, status, media_type, media_path, "
                " media_thumb, media_mime, media_name, media_size, "
                " media_seconds, media_thumb_data, media_proto) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    account_id,
                    chat_jid,
                    msg_id,
                    sender_jid,
                    sender_name,
                    text,
                    int(timestamp),
                    int(from_me),
                    status,
                    media_type or "",
                    media_path or "",
                    media_thumb or "",
                    media_mime or "",
                    media_name or "",
                    int(media_size or 0),
                    int(media_seconds or 0),
                    sqlite3.Binary(media_thumb_data) if media_thumb_data else None,
                    sqlite3.Binary(media_proto) if media_proto else None,
                ),
            )
            self._db.commit()
            return cur.rowcount > 0

    def import_history(self, account_id: str, conversations) -> int:
        """Impor satu bongkah riwayat dalam satu transaksi.

        ``conversations`` adalah daftar HistoryConversation. Judul dan unread
        tidak menimpa data yang lebih baru, dan pesan dideduplikasi lewat
        indeks unik (account_id, msg_id). Mengembalikan jumlah pesan baru.
        """
        inserted = 0
        with self._lock:
            for conv in conversations:
                last = (
                    max(conv.messages, key=lambda m: m.timestamp)
                    if conv.messages
                    else None
                )
                last_ts = max(int(conv.timestamp), last.timestamp if last else 0)
                snippet = last.text if last else ""
                self._db.execute(
                    "INSERT INTO conversations "
                    "(account_id, chat_jid, title, is_group, last_ts, last_snippet, unread) "
                    "VALUES (?, ?, ?, ?, ?, ?, ?) "
                    "ON CONFLICT(account_id, chat_jid) DO UPDATE SET "
                    "title=CASE WHEN excluded.title <> '' THEN excluded.title "
                    "           ELSE conversations.title END, "
                    "is_group=excluded.is_group, "
                    "last_ts=MAX(conversations.last_ts, excluded.last_ts), "
                    "last_snippet=CASE WHEN excluded.last_snippet <> '' "
                    "                  THEN excluded.last_snippet "
                    "                  ELSE conversations.last_snippet END, "
                    "unread=MAX(conversations.unread, excluded.unread)",
                    (
                        account_id,
                        conv.chat_jid,
                        conv.title,
                        int(conv.is_group),
                        last_ts,
                        snippet,
                        max(0, int(conv.unread)),
                    ),
                )
                for index, message in enumerate(conv.messages):
                    msg_id = message.msg_id or f"hist-{conv.chat_jid}-{index}"
                    proto = message.media_proto_bytes()
                    cur = self._db.execute(
                        "INSERT OR IGNORE INTO messages "
                        "(account_id, chat_jid, msg_id, sender_jid, sender_name, "
                        " text, timestamp, from_me, status, media_type, "
                        " media_mime, media_name, media_size, media_seconds, "
                        " media_thumb_data, media_proto) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'sent', ?, ?, ?, ?, ?, ?, ?)",
                        (
                            account_id,
                            conv.chat_jid,
                            msg_id,
                            message.sender_jid,
                            message.sender_name,
                            message.text,
                            int(message.timestamp),
                            int(message.from_me),
                            message.media_type or "",
                            message.media_mime or "",
                            message.media_name or "",
                            int(message.media_size or 0),
                            int(message.media_seconds or 0),
                            sqlite3.Binary(message.media_thumb)
                            if message.media_thumb
                            else None,
                            sqlite3.Binary(proto) if proto else None,
                        ),
                    )
                    inserted += max(0, cur.rowcount)
            self._db.commit()
        return inserted

    def update_status(self, account_id: str, msg_id: str, status: str) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE messages SET status = ? WHERE account_id = ? AND msg_id = ?",
                (status, account_id, msg_id),
            )
            self._db.commit()

    def update_media(
        self,
        account_id: str,
        msg_id: str,
        *,
        path: str = "",
        thumb: str = "",
        mime: str = "",
        name: str = "",
        size: int = 0,
        seconds: int = 0,
    ) -> None:
        with self._lock:
            self._db.execute(
                "UPDATE messages SET "
                "media_path=CASE WHEN ? <> '' THEN ? ELSE media_path END, "
                "media_thumb=CASE WHEN ? <> '' THEN ? ELSE media_thumb END, "
                "media_mime=CASE WHEN ? <> '' THEN ? ELSE media_mime END, "
                "media_name=CASE WHEN ? <> '' THEN ? ELSE media_name END, "
                "media_size=CASE WHEN ? > 0 THEN ? ELSE media_size END, "
                "media_seconds=CASE WHEN ? > 0 THEN ? ELSE media_seconds END "
                "WHERE account_id = ? AND msg_id = ?",
                (
                    path, path,
                    thumb, thumb,
                    mime, mime,
                    name, name,
                    int(size or 0), int(size or 0),
                    int(seconds or 0), int(seconds or 0),
                    account_id, msg_id,
                ),
            )
            self._db.commit()

    def reconcile_message(
        self, account_id: str, local_id: str, server_id: str, timestamp: int
    ) -> None:
        """Ganti id lokal pesan optimistis dengan id dari server."""
        with self._lock:
            self._db.execute(
                "UPDATE messages SET msg_id = ?, timestamp = ?, status = 'sent' "
                "WHERE account_id = ? AND msg_id = ?",
                (server_id, int(timestamp), account_id, local_id),
            )
            self._db.commit()

    def load_messages(
        self, account_id: str, chat_jid: str, limit: int = 200
    ) -> list[sqlite3.Row]:
        with self._lock:
            rows = self._db.execute(
                "SELECT * FROM ("
                "  SELECT * FROM messages "
                "  WHERE account_id = ? AND chat_jid = ? "
                "  ORDER BY timestamp DESC, id DESC LIMIT ?"
                ") ORDER BY timestamp ASC, id ASC",
                (account_id, chat_jid, limit),
            ).fetchall()
            return list(rows)

    def latest_message_rows(self) -> dict[tuple[str, str], sqlite3.Row]:
        """Pesan terbaru untuk tiap ``(account_id, chat_jid)``.

        Dipakai untuk membangun ulang cuplikan daftar chat dari pesan yang
        benar-benar ada. Tanpa ini, baris ``conversations.last_snippet`` bisa
        basi (mis. tetap "Foto" padahal pesannya sudah dibuang atau teks).
        """
        with self._lock:
            rows = self._db.execute(
                "SELECT m.* FROM messages m "
                "JOIN ("
                "  SELECT account_id, chat_jid, MAX(timestamp) AS ts "
                "  FROM messages GROUP BY account_id, chat_jid"
                ") g ON m.account_id = g.account_id "
                "   AND m.chat_jid = g.chat_jid AND m.timestamp = g.ts "
                "GROUP BY m.account_id, m.chat_jid"
            ).fetchall()
            out: dict[tuple[str, str], sqlite3.Row] = {}
            for row in rows:
                out[(row["account_id"], row["chat_jid"])] = row
            return out

    def count_messages(self) -> dict[str, Any]:
        with self._lock:
            row = self._db.execute("SELECT COUNT(*) AS n FROM messages").fetchone()
            return {"messages": row["n"]}

    def delete_conversation(self, account_id: str, chat_jid: str) -> None:
        """Hapus satu percakapan beserta seluruh pesan dan foto profilnya."""
        with self._lock:
            self._db.execute(
                "DELETE FROM messages WHERE account_id = ? AND chat_jid = ?",
                (account_id, chat_jid),
            )
            self._db.execute(
                "DELETE FROM avatars WHERE account_id = ? AND jid = ?",
                (account_id, chat_jid),
            )
            self._db.execute(
                "DELETE FROM conversations WHERE account_id = ? AND chat_jid = ?",
                (account_id, chat_jid),
            )
            self._db.commit()

    def delete_account_data(self, account_id: str) -> None:
        """Hapus seluruh data milik satu akun (obrolan, pesan, kontak, foto)."""
        with self._lock:
            for table in ("messages", "conversations", "contacts", "avatars"):
                self._db.execute(
                    f"DELETE FROM {table} WHERE account_id = ?", (account_id,)
                )
            self._db.execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            self._db.commit()

    def prune_broken_media(self) -> int:
        """Buang pesan media kosong yang tidak punya isi apa pun.

        Bug lama menandai SETIAP pesan (termasuk teks) sebagai ``image`` tanpa
        menyimpan teks maupun berkasnya, sehingga muncul gelembung "Foto \u00b7
        Media tidak tersedia" yang menyesatkan. Baris semacam itu tidak bisa
        dipulihkan (isinya sudah hilang), jadi dibersihkan: hanya yang tidak
        punya teks, tidak punya berkas, dan tidak punya proto media.
        """
        with self._lock:
            cur = self._db.execute(
                "DELETE FROM messages "
                "WHERE media_type <> '' "
                "  AND (media_path IS NULL OR media_path = '') "
                "  AND media_proto IS NULL "
                "  AND (media_thumb_data IS NULL OR length(media_thumb_data) = 0) "
                "  AND TRIM(COALESCE(text, '')) = ''"
            )
            self._db.commit()
            return max(0, cur.rowcount)
