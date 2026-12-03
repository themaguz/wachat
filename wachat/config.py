"""Konfigurasi akun dan lokasi berkas runtime."""

from __future__ import annotations

import json
import os
import re
import tomllib
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

APP_ID = "id.wachat.Wachat"
APP_NAME = "Wachat"
APP_VERSION = "0.6.0"

DEFAULT_COLORS = [
    "#3584e4",
    "#e5a50a",
    "#2ec27e",
    "#e66100",
    "#9141ac",
    "#c01c28",
]


def config_dir() -> Path:
    base = os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config")
    return Path(base) / "wachat"


def data_dir() -> Path:
    base = os.environ.get("XDG_DATA_HOME") or (Path.home() / ".local" / "share")
    return Path(base) / "wachat"


def config_path() -> Path:
    return config_dir() / "config.toml"


def settings_path() -> Path:
    return config_dir() / "settings.json"


def db_path() -> Path:
    return data_dir() / "wachat.db"


def display_path(path: Path) -> str:
    """Tampilkan path secara portabel: ganti direktori home dengan ``~``."""
    path = Path(path)
    try:
        relative = path.relative_to(Path.home())
    except ValueError:
        return str(path)
    return "~" if not relative.parts else "~/" + str(relative)


def load_settings() -> dict:
    """Baca preferensi UI (mis. tema). Berkas rusak tidak menggagalkan app."""
    path = settings_path()
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_setting(key: str, value: object) -> bool:
    """Simpan satu preferensi tanpa menghapus preferensi lainnya."""
    data = load_settings()
    data[key] = value
    path = settings_path()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(".json.tmp")
        temporary.write_text(
            json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8"
        )
        temporary.replace(path)
    except OSError:
        return False
    return True


def load_theme(default: str = "default") -> str:
    value = load_settings().get("theme")
    return value if isinstance(value, str) and value else default


@dataclass(frozen=True)
class AccountConfig:
    id: str
    label: str
    backend: str = "neonize"
    color: str = DEFAULT_COLORS[0]
    session: str = ""
    enabled: bool = True

    @property
    def short_label(self) -> str:
        """Label pendek untuk penanda di daftar chat, mis. 'Nomor 1' -> 'No1'."""
        label = self.label.strip()
        if not label:
            return self.id
        if label.lower().startswith("nomor "):
            return "No" + label[6:].strip()
        return label if len(label) <= 8 else label[:8]


DEFAULT_CONFIG = """\
# Konfigurasi Wachat
#
# Setiap [[account]] adalah satu koneksi WhatsApp. UI menggabungkan semua
# akun dalam satu daftar chat, dan balasan otomatis dikirim lewat akun
# pemilik percakapan.
#
# Cara termudah: jalankan aplikasi, lalu menu kanan atas ->
# "Tambah akun WhatsApp". Blok [[account]] akan ditambahkan otomatis
# dan jendela QR langsung muncul.
#
# Contoh bila ingin menulis manual:
#
# [[account]]
# id = "wa-utama"
# label = "Nomor 1"
# backend = "neonize"
# session = "wa-utama"        # nama berkas sesi neonize
# color = "#3584e4"
"""


def load_accounts(path: Path | None = None) -> list[AccountConfig]:
    """Muat daftar akun. Jika berkas belum ada, tulis contoh lalu pakai itu."""
    path = Path(path) if path else config_path()
    if not path.exists():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(DEFAULT_CONFIG, encoding="utf-8")

    try:
        raw = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError) as exc:
        raise ValueError(f"Tidak bisa membaca {path}: {exc}") from exc

    entries = raw.get("account", [])
    if not isinstance(entries, list):
        raise ValueError(f"{path}: 'account' harus berupa daftar [[account]]")

    accounts: list[AccountConfig] = []
    seen: set[str] = set()
    for index, entry in enumerate(entries):
        if not isinstance(entry, dict):
            continue
        account_id = str(entry.get("id", "")).strip()
        if not account_id:
            raise ValueError(f"{path}: akun ke-{index + 1} tidak punya 'id'")
        if account_id in seen:
            raise ValueError(f"{path}: id akun '{account_id}' dipakai dua kali")
        seen.add(account_id)

        backend = str(entry.get("backend", "neonize")).strip().lower()
        if backend != "neonize":
            raise ValueError(
                f"{path}: backend '{backend}' tidak dikenal (hanya 'neonize')"
            )

        accounts.append(
            AccountConfig(
                id=account_id,
                label=str(entry.get("label", account_id)),
                backend=backend,
                color=str(entry.get("color", DEFAULT_COLORS[index % len(DEFAULT_COLORS)])),
                session=str(entry.get("session", account_id)),
                enabled=bool(entry.get("enabled", True)),
            )
        )
    return accounts


def unique_account_id(label: str, existing: Iterable[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", label.lower()).strip("-") or "wa"
    taken = set(existing)
    candidate = base
    index = 2
    while candidate in taken:
        candidate = f"{base}-{index}"
        index += 1
    return candidate


def append_account(config: AccountConfig, path: Path | None = None) -> None:
    """Tambahkan satu blok [[account]] ke akhir config.toml."""
    path = Path(path) if path else config_path()
    block = (
        "\n[[account]]\n"
        f"id = {json.dumps(config.id)}\n"
        f"label = {json.dumps(config.label)}\n"
        f"backend = {json.dumps(config.backend)}\n"
        f"session = {json.dumps(config.session)}\n"
        f"color = {json.dumps(config.color)}\n"
    )
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("a", encoding="utf-8") as handle:
        handle.write(block)


def _block_account_id(block: list[str]) -> str:
    """Ambil nilai ``id`` dari satu blok ``[[account]]``."""
    for line in block:
        stripped = line.strip()
        if stripped.startswith("id") and "=" in stripped:
            try:
                return json.loads(stripped.split("=", 1)[1].strip())
            except (json.JSONDecodeError, ValueError):
                return ""
    return ""


def update_account(
    account_id: str,
    *,
    label: str | None = None,
    color: str | None = None,
    path: Path | None = None,
) -> bool:
    """Perbarui ``label``/``color`` pada blok ``[[account]]`` tertentu.

    Seperti :func:`remove_account`, penyuntingan dilakukan baris demi baris
    agar komentar dan format berkas tetap utuh. Mengembalikan True bila ada
    nilai yang benar-benar berubah.
    """
    path = Path(path) if path else config_path()
    if not path.exists():
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return False

    out: list[str] = []
    changed = False
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        if line.strip() != "[[account]]":
            out.append(line)
            index += 1
            continue
        end = index + 1
        while end < total and lines[end].strip() != "[[account]]":
            end += 1
        block = lines[index:end]
        if _block_account_id(block) != account_id:
            out.extend(block)
            index = end
            continue
        for block_line in block:
            stripped = block_line.strip()
            if label is not None and stripped.startswith("label") and "=" in stripped:
                if block_line != f"label = {json.dumps(label)}\n":
                    block_line = f"label = {json.dumps(label)}\n"
                    changed = True
            elif color is not None and stripped.startswith("color") and "=" in stripped:
                if block_line != f"color = {json.dumps(color)}\n":
                    block_line = f"color = {json.dumps(color)}\n"
                    changed = True
            out.append(block_line)
        index = end

    if not changed:
        return False
    try:
        path.write_text("".join(out), encoding="utf-8")
    except OSError:
        return False
    return True


def remove_account(account_id: str, path: Path | None = None) -> bool:
    """Hapus blok ``[[account]]`` dengan ``id`` tertentu dari config.toml.

    Penghapusan dilakukan baris demi baris agar komentar dan blok akun lain
    tetap utuh (``tomllib`` hanya bisa membaca, tidak menulis). Mengembalikan
    True bila ada blok yang benar-benar dibuang.
    """
    path = Path(path) if path else config_path()
    if not path.exists():
        return False
    try:
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
    except OSError:
        return False

    out: list[str] = []
    removed = False
    index = 0
    total = len(lines)
    while index < total:
        line = lines[index]
        if line.strip() != "[[account]]":
            out.append(line)
            index += 1
            continue
        # Kumpulkan blok sampai [[account]] berikutnya atau akhir berkas.
        end = index + 1
        while end < total and lines[end].strip() != "[[account]]":
            end += 1
        block = lines[index:end]
        if _block_account_id(block) == account_id:
            removed = True
        else:
            out.extend(block)
        index = end

    if not removed:
        return False
    try:
        path.write_text("".join(out), encoding="utf-8")
    except OSError:
        return False
    return True
