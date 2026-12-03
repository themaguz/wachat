#!/usr/bin/env bash
# Jalankan Wachat dengan pemeriksaan dependensi sederhana.
set -euo pipefail
cd "$(dirname "$0")"

PYTHON=python3
if [ -x .venv/bin/python ]; then
    PYTHON=.venv/bin/python
fi

if ! "$PYTHON" - <<'PY' >/dev/null 2>&1
import gi
gi.require_version("Gtk", "4.0")
gi.require_version("Adw", "1")
from gi.repository import Adw, Gtk
PY
then
    cat <<'EOF'
Binding GTK4/libadwaita belum lengkap.

Di Ubuntu/Mint/Debian:
    sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1

Setelah itu jalankan lagi ./run.sh
EOF
    exit 1
fi

# Renderer GL bawaan GTK 4.14 (ngl) salah menggambar teks pada driver
# NVIDIA lama: nama dan cuplikan chat hilang saat daftar digulir. Renderer
# GL lama terbukti benar dan paling mulus di mesin ini (60 fps, tanpa jeda).
# Bisa ditimpa bila perlu:  GSK_RENDERER=vulkan ./run.sh
export GSK_RENDERER="${GSK_RENDERER:-gl}"

exec "$PYTHON" -m wachat "$@"
