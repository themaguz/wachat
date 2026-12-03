"""Uji Quick Chat tanpa GTK: pesan cepat + balasan otomatis.

Menguji dua lapis:

1. Logika murni di :mod:`wachat.quickchat` (normalisasi, simpan/muat, upsert).
2. Mesin balasan otomatis di ``AccountManager`` memakai akun palsu: balasan
   bawaan untuk non-kontak, aturan khusus per obrolan, opsi sekali, jeda
   (cooldown), serta pengabaian pesan sendiri dan grup.

Jalankan dari akar proyek:
    python3 tools/quickchat_test.py
"""

from __future__ import annotations

import os
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gi.repository import GLib  # noqa: E402

from wachat import quickchat  # noqa: E402
from wachat.account_manager import AccountManager  # noqa: E402
from wachat.accounts.base import (  # noqa: E402
    AccountState,
    BaseAccount,
    ContactInfo,
    IncomingMessage,
)
from wachat.config import AccountConfig, load_settings, save_setting  # noqa: E402
from wachat.storage import Storage  # noqa: E402

BUDI = "628111000001@s.whatsapp.net"
STRANGER = "629900000001@s.whatsapp.net"


class FakeAccount(BaseAccount):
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


def incoming(jid: str, msg_id: str, text: str, *, from_me: bool = False, is_group: bool = False) -> IncomingMessage:
    return IncomingMessage(
        chat_jid=jid,
        msg_id=msg_id,
        sender_jid="me" if from_me else jid,
        sender_name="Kawan",
        text=text,
        timestamp=int(time.time()),
        from_me=from_me,
        is_group=is_group,
    )


def config_with(*, enabled: bool = False, text: str = "", cooldown: int = 0, rules: dict | None = None) -> dict:
    return {
        "quick_messages": [],
        "auto_reply": {
            "enabled": enabled,
            "text": text,
            "cooldown": cooldown,
            "rules": rules or {},
        },
    }


def test_pure_logic() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CONFIG_HOME"] = str(Path(tmp) / "config")
        _run_pure_logic()


def _run_pure_logic() -> None:
    cfg = quickchat.default_config()
    entry = quickchat.upsert_message(cfg, title="Sapaan", body="Halo!")
    assert entry["body"] == "Halo!"
    assert quickchat.find_message(cfg, entry["id"]) is entry

    quickchat.upsert_message(cfg, title="Sapaan baru", body="Hai!", message_id=entry["id"])
    assert quickchat.find_message(cfg, entry["id"])["body"] == "Hai!"
    assert len(cfg["quick_messages"]) == 1, "upsert tidak boleh menambah entri baru"

    assert quickchat.remove_message(cfg, entry["id"]) is True
    assert quickchat.remove_message(cfg, "tidak-ada") is False
    assert cfg["quick_messages"] == []

    normalized = quickchat.normalize(
        {
            "quick_messages": [
                {"title": "kosong", "body": "   "},
                "bukan-dict",
                {"body": "  isi  "},
            ],
            "auto_reply": {
                "enabled": True,
                "cooldown": "bukan-angka",
                "rules": {"a|b": {"text": "   "}, "c|d": {"text": "ok"}},
            },
        }
    )
    assert len(normalized["quick_messages"]) == 1
    assert normalized["quick_messages"][0]["body"] == "isi"
    assert normalized["auto_reply"]["enabled"] is True
    assert normalized["auto_reply"]["cooldown"] == quickchat.DEFAULT_COOLDOWN
    assert set(normalized["auto_reply"]["rules"]) == {"c|d"}

    # save/load harus bertahan dan tidak menghapus preferensi lain.
    save_setting("theme", "gelap")
    assert quickchat.save(cfg) is True
    loaded = quickchat.load()
    assert loaded == quickchat.normalize(cfg)
    assert load_settings().get("theme") == "gelap", "menyimpan Quick Chat tidak merusak tema"


def test_auto_reply() -> None:
    with tempfile.TemporaryDirectory() as tmp:
        os.environ["XDG_CONFIG_HOME"] = str(Path(tmp) / "config")
        storage = Storage(Path(tmp) / "quickchat.db")
        manager = AccountManager(storage)
        account = FakeAccount(AccountConfig(id="no1", label="Nomor 1", backend="neonize"))
        manager.add_account(account)
        manager.load_history()
        manager.connect_all()
        spin(0.2)

        # Daftarkan Budi sebagai kontak buku telepon (punya nama + nomor).
        manager._apply_contacts(  # noqa: SLF001 - jalur yang sama seperti backend
            "no1",
            [ContactInfo(jid=BUDI, name="Budi", phone="628111000001")],
        )

        # 1. Balasan bawaan untuk non-kontak.
        manager.set_quick_chat(
            config_with(enabled=True, text="Halo, ini balasan otomatis.")
        )
        account.sent.clear()
        account._emit_message(incoming(STRANGER, "s1", "Hai"))
        spin(0.4)
        assert (STRANGER, "Halo, ini balasan otomatis.") in account.sent, (
            "non-kontak harus dapat balasan bawaan"
        )

        # 2. Kontak tidak dapat balasan bawaan.
        account.sent.clear()
        account._emit_message(incoming(BUDI, "b1", "Hai"))
        spin(0.4)
        assert account.sent == [], "kontak tidak boleh dapat balasan bawaan"

        # 3. Aturan khusus per obrolan menang atas balasan bawaan.
        manager.set_quick_chat(
            config_with(
                enabled=True,
                text="BALASAN BAWAAN",
                cooldown=0,
                rules={
                    quickchat.rule_key("no1", BUDI): {
                        "enabled": True,
                        "text": "Saya sedang sibuk.",
                        "once": False,
                        "last_reply": 0,
                    }
                },
            )
        )
        account.sent.clear()
        account._emit_message(incoming(BUDI, "b2", "Hai lagi"))
        spin(0.4)
        assert (BUDI, "Saya sedang sibuk.") in account.sent, "aturan khusus harus menang"

        # 4. Opsi "kirim sekali saja".
        manager.set_quick_chat(
            config_with(
                rules={
                    quickchat.rule_key("no1", BUDI): {
                        "enabled": True,
                        "text": "Sekali saja.",
                        "once": True,
                        "last_reply": 0,
                    }
                }
            )
        )
        account.sent.clear()
        account._emit_message(incoming(BUDI, "b3", "Pesan satu"))
        spin(0.4)
        assert (BUDI, "Sekali saja.") in account.sent, "balasan pertama harus terkirim"
        account.sent.clear()
        account._emit_message(incoming(BUDI, "b4", "Pesan dua"))
        spin(0.4)
        assert account.sent == [], "opsi sekali tidak boleh membalas lagi"

        # 5. Jeda (cooldown) menahan balasan beruntun.
        other = "629900000002@s.whatsapp.net"
        manager.set_quick_chat(config_with(enabled=True, text="OTW", cooldown=3600))
        account.sent.clear()
        account._emit_message(incoming(other, "o1", "Ping"))
        spin(0.4)
        assert (other, "OTW") in account.sent, "pesan pertama harus dibalas"
        account.sent.clear()
        account._emit_message(incoming(other, "o2", "Ping lagi"))
        spin(0.4)
        assert account.sent == [], "cooldown harus menahan balasan kedua"

        # 6. Pesan sendiri dan grup tidak pernah dibalas otomatis.
        manager.set_quick_chat(config_with(enabled=True, text="JANGAN", cooldown=0))
        account.sent.clear()
        account._emit_message(incoming("629900000003@s.whatsapp.net", "m1", "dari saya", from_me=True))
        account._emit_message(incoming("123456@g.us", "g1", "di grup", is_group=True))
        spin(0.4)
        assert account.sent == [], "pesan sendiri/grup tidak boleh dibalas otomatis"

        manager.shutdown()
        storage.close()


def main() -> int:
    test_pure_logic()
    test_auto_reply()
    print("OK: Quick Chat (pesan cepat + balasan otomatis) berjalan.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
