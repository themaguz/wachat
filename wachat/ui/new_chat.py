"""Dialog obrolan baru.

Logika pemilih kontak ada di :mod:`wachat.ui.contacts` supaya dialog Kontak
dan Obrolan Baru memakai daftar serta pemuatan latar belakang yang sama.
"""

from __future__ import annotations

from ..account_manager import AccountManager
from .contacts import ContactDialog


class NewChatDialog(ContactDialog):
    def __init__(self, manager: AccountManager):
        super().__init__(
            manager,
            title="Obrolan baru",
            subtitle="Pilih kontak untuk mulai mengobrol",
        )


__all__ = ["NewChatDialog"]
