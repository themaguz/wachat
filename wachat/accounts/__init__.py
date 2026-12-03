"""Pabrik backend akun."""

from __future__ import annotations

from ..config import AccountConfig
from .base import AccountState, BaseAccount, IncomingMessage, jid_user
from .neonize_backend import NeonizeAccount

__all__ = [
    "AccountState",
    "BaseAccount",
    "IncomingMessage",
    "jid_user",
    "create_account",
]


def create_account(config: AccountConfig) -> BaseAccount:
    if config.backend == "neonize":
        return NeonizeAccount(config)
    raise ValueError(f"backend tidak dikenal: {config.backend}")
