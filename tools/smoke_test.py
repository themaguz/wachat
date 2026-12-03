"""Uji cepat tanpa GTK: storage, AccountManager, dan routing kirim.

Akun palsu di bawah hanya hidup di dalam uji ini: tidak ada data contoh
di aplikasi, dan pesan baru dikirim saat uji memintanya.

Jalankan dari akar proyek:
    python3 tools/smoke_test.py
"""

from __future__ import annotations

import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gi.repository import GLib  # noqa: E402

from wachat.account_manager import AccountManager  # noqa: E402
from wachat.accounts.base import (  # noqa: E402
    AccountState,
    BaseAccount,
    HistoryConversation,
    IncomingMessage,
)
from wachat.config import AccountConfig  # noqa: E402
from wachat.storage import Storage  # noqa: E402


class FakeAccount(BaseAccount):
    """Akun uji: tidak punya koneksi jaringan, hanya mencatat pengiriman."""

    kind = "fake"

    def __init__(self, config: AccountConfig):
        super().__init__(config)
        self.sent: list[tuple[str, str]] = []

    def connect(self) -> None:
        self._set_state(AccountState.ONLINE)

    def disconnect(self) -> None:
        self._set_state(AccountState.OFFLINE)

    def send_text(self, chat_jid: str, text: str) -> None:
        if self.state is not AccountState.ONLINE:
            raise RuntimeError("akun uji belum terhubung")
        self.sent.append((chat_jid, text))


def spin(seconds: float) -> None:
    loop = GLib.MainLoop()
    GLib.timeout_add(int(seconds * 1000), loop.quit)
    loop.run()


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        storage = Storage(Path(tmp) / "test.db")
        manager = AccountManager(storage)
        no1 = FakeAccount(AccountConfig(id="no1", label="Nomor 1", backend="neonize"))
        no2 = FakeAccount(AccountConfig(id="no2", label="Nomor 2", backend="neonize"))
        manager.add_account(no1)
        manager.add_account(no2)
        manager.load_history()
        manager.connect_all()
        spin(0.3)
        assert all(a.state is AccountState.ONLINE for a in manager.accounts.values())

        budi = "628111000002@s.whatsapp.net"
        now = int(time.time())
        no1._emit_message(
            IncomingMessage(
                chat_jid=budi,
                msg_id="uji-no1-1",
                sender_jid=budi,
                sender_name="Budi",
                text="Halo dari nomor satu",
                timestamp=now - 60,
                chat_title="Budi",
            )
        )
        no2._emit_message(
            IncomingMessage(
                chat_jid=budi,
                msg_id="uji-no2-1",
                sender_jid=budi,
                sender_name="Budi",
                text="Halo dari nomor dua",
                timestamp=now - 30,
                chat_title="Budi",
            )
        )
        spin(0.3)

        store = manager.store
        count = store.get_n_items()
        print(f"percakapan gabungan: {count}")
        assert count == 2, "dua akun harus menghasilkan dua thread terpisah"

        timestamps = [store.get_item(i).timestamp for i in range(count)]
        assert timestamps == sorted(timestamps, reverse=True), "urutan tidak berdasarkan waktu"

        keys = {(store.get_item(i).account_id, store.get_item(i).chat_jid) for i in range(count)}
        assert ("no1", budi) in keys and ("no2", budi) in keys, "thread Budi harus terpisah per akun"

        target = manager.conversation_for("no1", budi)
        assert target is not None and target.unread == 1
        manager.open_conversation(target)
        assert target.unread == 0, "membuka percakapan harus menghapus unread"

        message = manager.send(target, "Halo dari smoke test")
        assert message is not None and message.status == "pending"
        spin(0.4)
        assert message.status == "sent", f"status pesan: {message.status}"
        assert no1.sent == [(budi, "Halo dari smoke test")], "balasan harus lewat akun no1"
        assert no2.sent == [], "akun lain tidak boleh ikut mengirim"
        assert manager.get_messages(target)[-1].text == "Halo dari smoke test"

        # Pesan masuk saat percakapan terbuka: unread harus tetap 0.
        no1._emit_message(
            IncomingMessage(
                chat_jid=budi,
                msg_id="uji-no1-2",
                sender_jid=budi,
                sender_name="Budi",
                text="Masuk saat percakapan terbuka",
                timestamp=now,
            )
        )
        spin(0.3)
        assert target.unread == 0, "percakapan yang terbuka tidak boleh menambah unread"

        # Tutup percakapan: pesan berikutnya menambah unread.
        manager.close_conversation()
        no1._emit_message(
            IncomingMessage(
                chat_jid=budi,
                msg_id="uji-no1-3",
                sender_jid=budi,
                sender_name="Budi",
                text="Masuk saat percakapan tertutup",
                timestamp=now + 1,
            )
        )
        spin(0.3)
        assert target.unread == 1, "pesan masuk saat tertutup harus menambah unread"

        # Kirim ganda tidak boleh membuat pesan dobel di penyimpanan.
        manager.open_conversation(target)
        manager.send(target, "Sekali saja")
        spin(0.4)
        texts = [m.text for m in manager.get_messages(target)]
        assert texts.count("Sekali saja") == 1

        # Riwayat awal (seperti HistorySync saat penautan) harus diimpor
        # dan tidak boleh terduplikasi bila bongkah yang sama datang lagi.
        sari = "628777000001@s.whatsapp.net"
        history = [
            HistoryConversation(
                chat_jid=sari,
                title="Sari",
                timestamp=now - 5,
                unread=3,
                is_group=False,
                messages=[
                    IncomingMessage(
                        chat_jid=sari,
                        msg_id="hist-sari-1",
                        sender_jid=sari,
                        sender_name="Sari",
                        text="Pesan lama dari riwayat",
                        timestamp=now - 5,
                    )
                ],
            )
        ]
        no1._emit_history(history)
        spin(0.3)
        imported = manager.conversation_for("no1", sari)
        assert imported is not None and imported.title == "Sari"
        assert imported.unread == 3
        assert len(manager.get_messages(imported)) == 1

        no1._emit_history(history)
        spin(0.3)
        assert len(manager.get_messages(imported)) == 1, "riwayat tidak boleh dobel"
        assert imported.unread == 3, "unread tidak boleh bertambah saat impor ulang"

        print("OK: storage, urutan, pemisahan akun, routing kirim, unread, dan riwayat berjalan.")
        manager.shutdown()
        storage.close()

        # Buka ulang database: riwayat harus tetap ada setelah restart.
        reopened = Storage(Path(tmp) / "test.db")
        assert len(reopened.load_conversations()) == 3, "3 percakapan harus tersimpan"
        persisted = reopened.load_messages("no1", budi)
        assert any(row["text"] == "Halo dari smoke test" for row in persisted)
        assert len(reopened.load_messages("no1", sari)) == 1
        reopened.close()
        print("OK: riwayat tetap ada setelah database dibuka ulang.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
