"""Entry point: python3 -m wachat"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="wachat",
        description="Klien WhatsApp multi-akun dengan satu daftar percakapan.",
    )
    parser.add_argument("--config", type=Path, help="berkas config.toml alternatif")
    parser.add_argument("--db", type=Path, help="berkas database SQLite alternatif")
    args, _unknown = parser.parse_known_args(argv)

    from .app import WachatApplication

    app = WachatApplication(config_file=args.config, database=args.db)
    return app.run([sys.argv[0]])


if __name__ == "__main__":
    raise SystemExit(main())
