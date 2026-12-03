"""Peluncur untuk instalasi terpaket (.deb / AppImage).

Menambahkan direktori aplikasi dan dependensi Python bawaan ke ``sys.path``
lalu menjalankan entry point normal, sehingga paket tidak bergantung pada
virtualenv di folder kerja pengembang.
"""

from __future__ import annotations

import sys
from pathlib import Path

BASE = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE / "vendor"))
sys.path.insert(0, str(BASE))

from wachat.__main__ import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())