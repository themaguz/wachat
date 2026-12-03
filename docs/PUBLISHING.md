# Panduan publikasi ke GitHub

Dokumen ini berisi teks siap tempel untuk halaman repo dan rilis, serta
daftar berkas yang perlu diunggah.

---

## 1. Pengaturan repositori

**Nama repo**: `wachat`

**Description (kolom About, maks. ±350 karakter)**:

> Klien WhatsApp multi-akun untuk Linux (GTK4 + libadwaita). Semua nomor
> dalam satu daftar obrolan, penanda warna per akun, status kontak aktif
> real-time, pesan cepat, balasan otomatis, dan lima tema. Data tersimpan
> lokal. Klien tidak resmi.

**Website**: (kosongkan, atau isi halaman Releases)

**Topics**:

```
whatsapp whatsapp-client gtk4 libadwaita python linux desktop-app
multi-account adwaita gnome neonize chat appimage debian-package
```

---

## 2. Berkas yang diunggah ke repo

Unggah **isi folder proyek** `~/Applications/wachat`, bukan folder
induknya. Yang perlu masuk repo:

```
wachat/
├── LICENSE
├── README.md
├── .gitignore
├── requirements.txt
├── run.sh
├── setup.sh
├── wachat/                 # kode aplikasi
├── packaging/              # .desktop, metainfo AppStream, skrip build
├── tools/                  # skrip uji logika
├── docs/                   # dokumen ini
├── wachat.svg
└── wachat_notif.svg
```

**Jangan** ikutkan (sudah ada di `.gitignore`):

```
.venv/          # virtualenv lokal, ±130 MB
build/          # hasil sementara build
dist/           # hasil paket .deb / AppImage
__pycache__/    # cache bytecode
*.db*           # database lokal
```

> Paket `.deb` dan `.AppImage` **tidak** di-commit ke repo. Unggah sebagai
> **aset Release** (lampiran biner), bukan berkas di dalam riwayat Git.

Perintah singkat:

```bash
cd ~/Applications/wachat
git init
git add .
git commit -m "Wachat 0.6.0: rilis publik pertama"
git branch -M main
git remote add origin https://github.com/themaguz/wachat.git
git push -u origin main
```

---

## 3. Identitas repo

Repo tujuan: `https://github.com/themaguz/wachat` (publik). Semua tautan di
`README.md`, `packaging/id.wachat.Wachat.metainfo.xml`, dan `Homepage` di
`packaging/build.sh` sudah diarahkan ke sana.

Bila suatu saat pindah akun atau organisasi, ganti tiga tempat itu lalu build
ulang dengan:

```bash
WACHAT_HOMEPAGE=https://github.com/NAMA-BARU/wachat ./packaging/build.sh
```

Ganti juga surel `Maintainer` di `packaging/build.sh` bila perlu.

---

## 4. Catatan rilis (Release)

**Tag**: `v0.6.0`
**Judul**: `Wachat v0.6.0 — Rilis publik pertama`

**Deskripsi (siap tempel)**:

```markdown
Rilis publik pertama Wachat: klien WhatsApp multi-akun untuk Linux.

### Yang baru

- **Satu daftar obrolan untuk semua akun.** Tidak perlu berpindah nomor;
  balasan otomatis dikirim lewat akun pemilik percakapan.
- **Penanda akun berupa cincin warna** pada avatar, sesuai warna profil akun.
- **Status real-time** di header: jumlah akun terhubung, jumlah kontak yang
  benar-benar sedang aktif, dan pesan belum dibaca.
- **Kelola akun dari dropdown akun**: tambah, edit nama/warna, putuskan
  tautan, atau hapus akun.
- **Pesan cepat dan balasan otomatis** per obrolan.
- **Lima tema**: Default, Gelap, Neobrutalism, Neobrutalism Dark, Whatsapp.
- **Dialog Tentang & Legal** yang menjelaskan status klien tidak resmi.
- Semua data disimpan lokal (`~/.config/wachat`, `~/.local/share/wachat`).

### Unduhan

| Berkas | Keterangan |
| --- | --- |
| `wachat_0.6.0_amd64.deb` | Debian / Ubuntu / Linux Mint. Dependensi Python sudah dibundel. |
| `Wachat-0.6.0-x86_64.AppImage` | Portabel. Butuh Python 3.12 + GTK 4 + libadwaita di sistem. |
| `SHA256SUMS` | Checksum untuk verifikasi unduhan. |

### Pemasangan

```bash
# Debian/Ubuntu/Mint
sudo apt install ./wachat_0.6.0_amd64.deb

# AppImage
chmod +x Wachat-0.6.0-x86_64.AppImage
./Wachat-0.6.0-x86_64.AppImage
```

### Peringatan

Wachat adalah klien tidak resmi dan tidak berafiliasi dengan WhatsApp LLC
maupun Meta Platforms, Inc. Penggunaan klien pihak ketiga dapat melanggar
Ketentuan Layanan WhatsApp dan berisiko membuat nomor Anda dibatasi atau
diblokir. Gunakan dengan risiko sendiri.
```

**Aset yang dilampirkan**: tiga berkas dari `dist/` (`*.deb`, `*.AppImage`,
`SHA256SUMS`).

---

## 5. Checklist singkat

- [x] Tautan repo diarahkan ke `themaguz/wachat`
- [x] `LICENSE` ada (MIT)
- [x] Kode sudah di-push ke `main`
- [ ] Tag `v0.6.0` dibuat dan Release diterbitkan
- [ ] Paket `.deb` + `.AppImage` + `SHA256SUMS` dilampirkan ke Release
- [ ] Tangkapan layar aplikasi asli ditambahkan (belum ada di repo)