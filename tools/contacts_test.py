"""Uji ``AccountManager._collect_contacts`` tanpa GTK.

Memastikan dialog obrolan baru/kontak tidak membaca ulang berkas sesi
WhatsApp (mahal) selama snapshot kontak di memori sudah terisi, dan tetap
memakai ``list_contacts()`` sebagai cadangan saat snapshot masih kosong.

Jalankan dari akar proyek:
    python3 tools/contacts_test.py
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from wachat.account_manager import AccountManager  # noqa: E402
from wachat.accounts.base import ContactInfo  # noqa: E402


class CountingAccount:
    """Akun minimal yang menghitung berapa kali ``list_contacts`` dipanggil."""

    def __init__(self, account_id: str, contacts: list[ContactInfo]):
        self.id = account_id
        self.label = account_id
        self.color = "#3584e4"
        self._contacts = contacts
        self.calls = 0

    def list_contacts(self) -> list[ContactInfo]:
        self.calls += 1
        return list(self._contacts)


def _sources(accounts: list[CountingAccount]):
    return [(a.id, a.label, a.color, a.list_contacts) for a in accounts]


def main() -> int:
    budi = ContactInfo(jid="6281@s.whatsapp.net", name="Budi", phone="6281")
    sari = ContactInfo(jid="6282@s.whatsapp.net", name="Sari", phone="6282")

    # 1. Snapshot kosong (pra-sync): buku telepon sesi dibaca lewat lister().
    acct = CountingAccount("no1", [budi])
    rows = AccountManager._collect_contacts(_sources([acct]), {})
    assert acct.calls == 1, "lister() harus dipakai saat snapshot kosong"
    assert [row["name"] for row in rows] == ["Budi"]

    # 2. Snapshot terisi: lister() dilewati, hasil tetap dari snapshot.
    snapshot = {("no1", budi.jid): (budi.name, budi.phone)}
    acct.calls = 0
    rows = AccountManager._collect_contacts(_sources([acct]), snapshot)
    assert acct.calls == 0, "lister() tidak boleh dipanggil saat snapshot terisi"
    assert [row["name"] for row in rows] == ["Budi"]

    # 3. Hanya akun yang belum punya snapshot yang dibaca.
    other = CountingAccount("no2", [sari])
    mixed = {("no1", budi.jid): (budi.name, budi.phone)}
    acct.calls = other.calls = 0
    rows = AccountManager._collect_contacts(_sources([acct, other]), mixed)
    assert acct.calls == 0, "akun yang sudah tersinkron tidak boleh dibaca ulang"
    assert other.calls == 1, "akun tanpa snapshot harus tetap dibaca"
    assert {row["name"] for row in rows} == {"Budi", "Sari"}

    # 4. Baris LID pada snapshot diabaikan (nomor telepon yang dipakai).
    lid_snapshot = {("no1", "5511@lid"): ("Budi", "6281")}
    rows = AccountManager._collect_contacts([], lid_snapshot)
    assert rows == [], "JID @lid tidak boleh muncul sebagai kontak"

    print("OK: _collect_contacts melewati buku telepon saat snapshot terisi.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
