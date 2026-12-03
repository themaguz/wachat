"""Uji cache kontak stale-while-revalidate tanpa GTK.

Tujuan: memastikan dialog obrolan baru/kontak tidak lagi menunggu pembacaan
buku telepon setiap kali dibuka.

- Pemuatan pertama tetap menunggu worker (cache kosong).
- Setelah cache terisi, panggilan berikutnya memanggil callback *seketika*.
- Saat cache ditandai usang, dialog tetap menerima data lama seketika, dan
  penyegaran dijadwalkan sedikit tertunda (agar dialog selesai dilukis dulu)
  lalu berjalan tanpa membaca ulang berkas sesi bila snapshot kontak terisi.

Jalankan dari akar proyek:
    python3 tools/contacts_cache_test.py
"""

from __future__ import annotations

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from gi.repository import GLib  # noqa: E402

from wachat.account_manager import AccountManager  # noqa: E402
from wachat.accounts.base import (  # noqa: E402
    AccountState,
    BaseAccount,
    ContactInfo,
)
from wachat.config import AccountConfig  # noqa: E402
from wachat.storage import Storage  # noqa: E402


class ListAccount(BaseAccount):
    """Akun uji yang menghitung berapa kali ``list_contacts`` dipanggil."""

    kind = "fake"

    def __init__(self, config: AccountConfig, contacts: list[ContactInfo]):
        super().__init__(config)
        self._phonebook = contacts
        self.calls = 0

    def connect(self) -> None:
        self._set_state(AccountState.ONLINE)

    def disconnect(self) -> None:
        self._set_state(AccountState.OFFLINE)

    def list_contacts(self) -> list[ContactInfo]:
        self.calls += 1
        return list(self._phonebook)

    def send_text(self, chat_jid: str, text: str) -> None:
        pass


def spin_until(predicate, timeout: float = 3.0) -> bool:
    """Jalankan main loop sampai ``predicate()`` benar atau waktu habis."""
    loop = GLib.MainLoop()
    done = {"value": False}

    def check() -> bool:
        if predicate():
            done["value"] = True
            loop.quit()
            return False
        return True

    GLib.timeout_add(10, check)
    GLib.timeout_add(int(timeout * 1000), loop.quit)
    loop.run()
    return done["value"]


def main() -> int:
    budi = ContactInfo(jid="6281@s.whatsapp.net", name="Budi", phone="6281")
    sari = ContactInfo(jid="6282@s.whatsapp.net", name="Sari", phone="6282")

    with tempfile.TemporaryDirectory() as tmp:
        storage = Storage(Path(tmp) / "test.db")
        manager = AccountManager(storage)
        account = ListAccount(
            AccountConfig(id="no1", label="Nomor 1", backend="neonize"),
            [budi, sari],
        )
        manager.add_account(account)
        manager.load_history()

        # 1. Cache kosong: pemuatan pertama menunggu worker selesai.
        got: list[list[dict]] = []
        manager.load_contacts_async(lambda rows: got.append(rows))
        assert got == [], "cache kosong tidak boleh menjawab seketika"
        assert spin_until(lambda: got), "worker kontak harus menyelesaikan pemuatan"
        assert account.calls == 1, "buku telepon dibaca sekali saat cache kosong"
        assert {row["name"] for row in got[0]} == {"Budi", "Sari"}
        assert manager.cached_contacts() is not None, "cache harus terisi setelah muat"

        # 2. Cache siap & bersih: callback dipanggil seketika, tanpa baca ulang.
        immediate: list[list[dict]] = []
        manager.load_contacts_async(lambda rows: immediate.append(rows))
        assert immediate, "cache siap harus menjawab seketika"
        assert account.calls == 1, "tanpa penyegaran, buku telepon tidak dibaca lagi"

        # 3. Cache ditandai usang: dialog tetap dapat data lama seketika.
        manager._invalidate_contacts_cache()  # noqa: SLF001 - mensimulasikan pesan baru
        stale: list[list[dict]] = []
        manager.load_contacts_async(lambda rows: stale.append(rows))
        assert stale, "cache usang tetap harus menjawab seketika (data lama)"
        # Snapshot masih kosong di uji ini, jadi penyegaran membaca lister lagi.
        # Penyegaran sengaja ditunda sebentar, jadi tunggu callback kedua.
        assert spin_until(lambda: len(stale) == 2), (
            "penyegaran tertunda harus menyelesaikan pemuatan"
        )
        assert account.calls == 2, "penyegaran latar belakang membaca buku telepon"
        assert len(stale) == 2, (
            "cache usang: callback dipanggil dua kali (data lama lalu data segar)"
        )

        # 4. Snapshot terisi: penyegaran tidak membaca ulang berkas sesi.
        manager._contacts[("no1", budi.jid)] = ("Budi", "6281")  # noqa: SLF001
        manager._invalidate_contacts_cache()  # noqa: SLF001
        calls_before = account.calls
        fast: list[list[dict]] = []
        manager.load_contacts_async(lambda rows: fast.append(rows))
        assert fast, "dialog tetap terbuka seketika saat snapshot terisi"
        # Penyegaran ditunda; tunggu callback kedua sebagai penanda selesai.
        assert spin_until(lambda: len(fast) == 2), (
            "penyegaran tertunda harus menyelesaikan pemuatan"
        )
        assert account.calls == calls_before, (
            "penyegaran tidak boleh membaca buku telepon bila snapshot terisi"
        )
        assert len(fast) == 2, (
            "snapshot terisi: callback tetap dipanggil lagi dengan data segar"
        )

        # 5. prime_contacts memanaskan cache tanpa pemanggil dialog.
        fresh_storage = Storage(Path(tmp) / "prime.db")
        fresh = AccountManager(fresh_storage)
        fresh_account = ListAccount(
            AccountConfig(id="no1", label="Nomor 1", backend="neonize"), [budi]
        )
        fresh.add_account(fresh_account)
        fresh.prime_contacts()
        assert spin_until(lambda: fresh.cached_contacts() is not None)
        assert fresh_account.calls == 1
        fresh.shutdown()
        fresh_storage.close()

        manager.shutdown()
        storage.close()

    print("OK: cache kontak menjawab seketika dan tidak membaca sesi berulang kali.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())