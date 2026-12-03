"""Uji regresi: invarian urutan ListStore percakapan.

Menjalankan ribuan pesan masuk acak, balasan, dan perubahan timestamp mundur
untuk memastikan store selalu terurut menurun berdasarkan timestamp tanpa
duplikat. Berguna karena _ensure_order/_insert_sorted memakai asumsi halus
tentang kapan daftar masih terurut.

Jalankan dari akar proyek:
    python3 tools/order_test.py
"""

from __future__ import annotations

import random
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wachat.account_manager import AccountManager  # noqa: E402
from wachat.accounts.base import AccountState, BaseAccount, IncomingMessage  # noqa: E402
from wachat.config import AccountConfig  # noqa: E402
from wachat.storage import Storage  # noqa: E402


class FakeAccount(BaseAccount):
    kind = "fake"

    def connect(self):
        self._set_state(AccountState.ONLINE)

    def disconnect(self):
        self._set_state(AccountState.OFFLINE)

    def send_text(self, chat_jid, text):
        pass


def assert_sorted(manager, where):
    n = manager.store.get_n_items()
    ts = [manager.store.get_item(i).timestamp for i in range(n)]
    if ts != sorted(ts, reverse=True):
        for i in range(n - 1):
            if ts[i] < ts[i + 1]:
                a = manager.store.get_item(i)
                b = manager.store.get_item(i + 1)
                print(f"INVERSI @{i}: {a.chat_jid}={ts[i]} lalu {b.chat_jid}={ts[i + 1]}")
        raise AssertionError(f"urutan rusak saat {where}")
    keys = {
        (manager.store.get_item(i).account_id, manager.store.get_item(i).chat_jid)
        for i in range(n)
    }
    assert len(keys) == n, f"ada duplikat di store saat {where}"


def main() -> int:
    random.seed(7)
    with tempfile.TemporaryDirectory() as tmp:
        storage = Storage(Path(tmp) / "t.db")
        manager = AccountManager(storage)
        acct = FakeAccount(AccountConfig(id="acc", label="Akun", backend="neonize"))
        manager.add_account(acct)
        manager.load_history()
        acct.connect()

        base = 1_700_000_000
        n_chats = 300
        jids = [f"62812{i:08d}@s.whatsapp.net" for i in range(n_chats)]

        # Kirim acak ke berbagai chat, kadang menambah pesan baru ke chat lama.
        for step in range(2000):
            jid = random.choice(jids)
            ts = base + random.randint(0, 100_000)
            manager._handle_incoming(
                IncomingMessage(
                    chat_jid=jid,
                    msg_id=f"m-{step}",
                    sender_jid=jid,
                    sender_name="X",
                    text=f"p{step}",
                    timestamp=ts,
                ),
                "acc",
            )
            assert_sorted(manager, f"step {step}")

        assert manager.store.get_n_items() > 50, manager.store.get_n_items()

        # Balas ke chat teracak: timestamp naik -> harus pindah ke atas.
        for _ in range(200):
            c = manager.store.get_item(random.randrange(manager.store.get_n_items()))
            before = manager.store.get_n_items()
            manager.send(c, "balasan")
            assert manager.store.get_n_items() == before
            assert_sorted(manager, "send")

        # _ensure_order dengan timestamp yang turun (mis. pesan lama masuk).
        for _ in range(200):
            idx = random.randrange(manager.store.get_n_items())
            c = manager.store.get_item(idx)
            c.timestamp = base - random.randint(0, 1000)
            manager._ensure_order(c)
            assert_sorted(manager, "ensure_order")

        print(f"OK: {manager.store.get_n_items()} percakapan, urutan terjaga.")
        manager.shutdown()
        storage.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
