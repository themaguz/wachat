"""Quick Chat: pesan cepat dan balasan otomatis (khusus aplikasi ini).

Modul ini murni logika + penyimpanan, tanpa GTK, supaya bisa diuji tanpa
display dan dipakai ``AccountManager`` (balasan otomatis) maupun UI.

Data disimpan di ``settings.json`` pada kunci ``quick_chat``::

    {
      "quick_messages": [
        {"id": "...", "title": "Sapaan", "body": "Halo! Ada yang bisa dibantu?"}
      ],
      "auto_reply": {
        "enabled": false,
        "text": "",
        "cooldown": 300,
        "rules": {
          "no1|6281@s.whatsapp.net": {
            "enabled": true, "text": "Saya sedang sibuk.",
            "once": false, "last_reply": 0
          }
        }
      }
    }

``rules`` dikunci dengan ``rule_key(account_id, jid)`` sehingga satu chat
punya satu aturan balasan otomatis.
"""

from __future__ import annotations

import uuid

from .config import load_settings, save_setting

SETTINGS_KEY = "quick_chat"

# Lama jeda bawaan antar balasan otomatis per chat (detik). Mencegah balasan
# beruntun ketika lawan mengirim beberapa pesan sekaligus, sekaligus menahan
# loop bila lawan ternyata bot yang membalas otomatis juga.
DEFAULT_COOLDOWN = 300


def default_config() -> dict:
    """Konfigurasi Quick Chat kosong yang selalu berbentuk sama."""
    return {
        "quick_messages": [],
        "auto_reply": {
            "enabled": False,
            "text": "",
            "cooldown": DEFAULT_COOLDOWN,
            "rules": {},
        },
    }


def rule_key(account_id: str, jid: str) -> str:
    return f"{account_id}|{jid}"


def parse_rule_key(key: str) -> tuple[str, str]:
    account_id, _, jid = (key or "").partition("|")
    return account_id, jid


def new_id() -> str:
    return uuid.uuid4().hex


def normalize(raw: object) -> dict:
    """Rapikan data dari berkas agar UI/engine tidak perlu cek bentuk terus."""
    config = default_config()
    if not isinstance(raw, dict):
        return config

    messages = raw.get("quick_messages")
    if isinstance(messages, list):
        cleaned: list[dict] = []
        seen_ids: set[str] = set()
        for item in messages:
            if not isinstance(item, dict):
                continue
            body = str(item.get("body", "") or "").strip()
            if not body:
                continue
            message_id = str(item.get("id", "") or "").strip() or new_id()
            if message_id in seen_ids:
                message_id = new_id()
            seen_ids.add(message_id)
            cleaned.append(
                {
                    "id": message_id,
                    "title": str(item.get("title", "") or "").strip(),
                    "body": body,
                }
            )
        config["quick_messages"] = cleaned

    auto = raw.get("auto_reply")
    if isinstance(auto, dict):
        target = config["auto_reply"]
        target["enabled"] = bool(auto.get("enabled"))
        target["text"] = str(auto.get("text", "") or "")
        try:
            target["cooldown"] = max(0, int(auto.get("cooldown", DEFAULT_COOLDOWN)))
        except (TypeError, ValueError):
            target["cooldown"] = DEFAULT_COOLDOWN
        rules = auto.get("rules")
        if isinstance(rules, dict):
            parsed: dict[str, dict] = {}
            for key, value in rules.items():
                if not isinstance(value, dict):
                    continue
                text = str(value.get("text", "") or "").strip()
                if not text:
                    continue
                try:
                    last_reply = float(value.get("last_reply", 0) or 0)
                except (TypeError, ValueError):
                    last_reply = 0.0
                parsed[str(key)] = {
                    "enabled": bool(value.get("enabled", True)),
                    "text": text,
                    "once": bool(value.get("once", False)),
                    "last_reply": last_reply,
                }
            target["rules"] = parsed
    return config


def load() -> dict:
    """Muat konfigurasi Quick Chat dari settings.json."""
    return normalize(load_settings().get(SETTINGS_KEY))


def save(config: dict) -> bool:
    """Simpan konfigurasi Quick Chat (dinormalisasi lebih dulu)."""
    return save_setting(SETTINGS_KEY, normalize(config))


def find_message(config: dict, message_id: str) -> dict | None:
    for item in config.get("quick_messages", []):
        if item.get("id") == message_id:
            return item
    return None


def upsert_message(config: dict, *, title: str, body: str, message_id: str = "") -> dict:
    """Tambah/ubah satu pesan cepat dan kembalikan entri yang disimpan."""
    body = (body or "").strip()
    title = (title or "").strip()
    messages = config.setdefault("quick_messages", [])
    if message_id:
        for item in messages:
            if item.get("id") == message_id:
                item["title"] = title
                item["body"] = body
                return item
    entry = {"id": new_id(), "title": title, "body": body}
    messages.append(entry)
    return entry


def remove_message(config: dict, message_id: str) -> bool:
    messages = config.get("quick_messages", [])
    for index, item in enumerate(messages):
        if item.get("id") == message_id:
            messages.pop(index)
            return True
    return False


__all__ = [
    "DEFAULT_COOLDOWN",
    "SETTINGS_KEY",
    "default_config",
    "find_message",
    "load",
    "new_id",
    "normalize",
    "parse_rule_key",
    "remove_message",
    "rule_key",
    "save",
    "upsert_message",
]