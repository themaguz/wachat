#!/usr/bin/env bash
# Siapkan dependensi opsional (neonize + QR) di virtualenv .venv.
set -euo pipefail
cd "$(dirname "$0")"

if ! python3 - <<'PY' >/dev/null 2>&1
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
PY
then
    cat <<'EOF'
Binding GTK4/libadwaita belum ada. Jalankan dulu:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
EOF
    exit 1
fi

if [ ! -x .venv/bin/python ]; then
    echo "Membuat .venv (memakai paket Python sistem)..."
    python3 -m venv --system-site-packages --without-pip .venv
fi

echo "Memasang neonize dan qrcode ke .venv ..."
if python3 -m pip --version >/dev/null 2>&1 && python3 -m pip --help 2>/dev/null | grep -q -- "--python"; then
    python3 -m pip --python .venv install --upgrade neonize "qrcode[pil]"
elif command -v pip >/dev/null 2>&1 && pip --help 2>/dev/null | grep -q -- "--python"; then
    pip --python .venv install --upgrade neonize "qrcode[pil]"
else
    cat <<'EOF'
Pip terlalu lama untuk memasang ke .venv secara otomatis.

Alternatif:
    .venv/bin/python -m ensurepip --upgrade
    .venv/bin/python -m pip install neonize "qrcode[pil]"
EOF
    exit 1
fi

echo
echo "Selesai. Jalankan aplikasi dengan: ./run.sh"
echo "Lalu buka menu kanan atas -> Tambah akun WhatsApp."
