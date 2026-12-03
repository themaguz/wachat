"""Pemformatan kecil untuk UI."""

from __future__ import annotations

from datetime import datetime, timedelta

BULAN = [
    "Jan", "Feb", "Mar", "Apr", "Mei", "Jun",
    "Jul", "Agu", "Sep", "Okt", "Nov", "Des",
]


def format_time(timestamp: int) -> str:
    if not timestamp:
        return ""
    moment = datetime.fromtimestamp(timestamp)
    now = datetime.now()
    if moment.date() == now.date():
        return moment.strftime("%H:%M")
    if moment.date() == (now - timedelta(days=1)).date():
        return "Kemarin"
    if moment.year == now.year:
        return f"{moment.day} {BULAN[moment.month - 1]}"
    return f"{moment.day} {BULAN[moment.month - 1]} {moment.year}"


def format_full_time(timestamp: int) -> str:
    if not timestamp:
        return ""
    moment = datetime.fromtimestamp(timestamp)
    return f"{moment.day} {BULAN[moment.month - 1]} {moment.year}, {moment:%H:%M}"


def format_phone(phone: str) -> str:
    """Rapikan nomor telepon menjadi bentuk yang mudah dibaca.

    Nomor WhatsApp tersimpan sebagai digit (mis. ``6281234567890``). Fungsi
    ini menambahkan tanda ``+`` di depan nomor yang diawali kode negara 62
    dan memberi spasi per kelompok agar tidak tampak seperti angka acak.
    """
    digits = "".join(ch for ch in (phone or "") if ch.isdigit())
    if not digits:
        return ""
    if digits.startswith("62"):
        rest = digits[2:]
        prefix = "+62 "
    elif digits.startswith("0"):
        rest = digits[1:]
        prefix = "+62 "
    else:
        rest = digits
        prefix = "+"
    groups: list[str] = []
    while len(rest) > 4:
        groups.append(rest[:4])
        rest = rest[4:]
    if rest:
        groups.append(rest)
    return prefix + " ".join(groups)
