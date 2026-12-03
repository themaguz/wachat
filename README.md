# Wachat

Klien WhatsApp multi-akun bergaya Pidgin: **satu daftar percakapan** untuk
semua nomor, dengan penanda warna per akun. Balasan otomatis dikirim lewat
akun pemilik percakapan, jadi tidak ada risiko salah nomor.

Tidak ada chat contoh. Daftar percakapan hanya berisi pesan sungguhan dari
akun WhatsApp yang Anda tautkan.

## Instalasi

**Debian / Ubuntu / Linux Mint** — paket `.deb` sudah membawa seluruh
dependensi Python (neonize, dll.):

```bash
sudo apt install ./wachat_0.6.0_amd64.deb
```

**AppImage** — portabel, tidak perlu dipasang. Butuh Python 3.12 dan GTK 4 +
libadwaita pada sistem:

```bash
chmod +x Wachat-0.6.0-x86_64.AppImage
./Wachat-0.6.0-x86_64.AppImage
```

Kedua paket tersedia di [halaman Releases](https://github.com/themaguz/wachat/releases).
Untuk membangunnya sendiri:

```bash
./packaging/build.sh          # hasil di dist/
```

## Arsitektur

```
UI (GTK4 + libadwaita)
   │  hanya kenal Conversation dan Message generik
   ▼
AccountManager  ──► Gio.ListStore (daftar gabungan, urut waktu terakhir)
   ├── Account(nomor 1) ──► neonize ──► WhatsApp
   ├── Account(nomor 2) ──► neonize ──► WhatsApp
   └── (nanti: protokol lain)
   │
   ▼
SQLite (satu DB, kolom account_id di setiap tabel)
```

## Menjalankan dari kode sumber

Pasang binding GTK4 sekali saja:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

Siapkan dependensi WhatsApp (membuat `.venv` dan memasang neonize):

```bash
cd ~/Applications/wachat
./setup.sh
```

Jalankan:

```bash
./run.sh
```

Saat pertama dibuka belum ada akun. Klik **Tambah akun WhatsApp** di tengah
jendela (atau menu kanan atas → *Tambah akun WhatsApp*), beri nama, lalu
scan kode QR yang muncul:

**WhatsApp di ponsel → Perangkat tertaut → Tautkan perangkat.**

Setelah tertaut, pesan dan percakapan asli akan muncul di daftar. WhatsApp
mengirim riwayat chat beberapa saat setelah penautan (biasanya < 30 detik);
aplikasi menampilkan "Menyinkronkan riwayat chat…" selama menunggu.
Tambahkan nomor kedua dengan cara yang sama; keduanya tampil dalam satu
daftar dengan titik warna berbeda.

## Fitur antarmuka

- **Obrolan Baru** (`Ctrl+N`) membuka dialog kontak seketika: daftar kontak
  di-cache dan disegarkan diam-diam di latar belakang, jadi tidak menunggu
  pembacaan buku telepon walau berisi ribuan entri. Daftarnya juga *malas*
  (`Gtk.ListView` + model virtual): hanya baris yang terlihat yang
  benar-benar dibuat, sisanya muncul saat digulir. Dialognya punya tombol
  tutup (✕) di kanan atas untuk membatalkan.
- **Kelola akun dari menu akun**: tombol akun di kanan atas menampilkan
  pemilih filter (*Semua akun* atau satu akun) sekaligus aksi per akun.
  Tekan ikon ✕ di samping sebuah akun untuk **Edit akun** (nama & warna),
  **Putuskan tautan**, atau **Hapus akun**. **Tambah akun WhatsApp…** juga
  ada di menu yang sama.
- **Status real-time**: judul jendela menampilkan `Wachat v<versi>` dan
  subjudul seperti *Terhubung 2 Akun · 10 Kontak sedang Aktif*, dihitung dari
  kehadiran (presence) kontak yang benar-benar online — bukan status akun
  Anda sendiri. Angka *belum dibaca* ditambahkan bila ada.
- **Penanda akun pada avatar**: avatar setiap baris chat dan header obrolan
  memakai cincin (border) berwarna sesuai warna profil akun, sehingga obrolan
  dari nomor berbeda mudah dibedakan sekilas.
- **Tutup ke tray**: menekan tombol tutup jendela tidak menghentikan aplikasi.
  Wachat tetap berjalan di ikon tray; klik ikon untuk membuka lagi, atau
  pilih **Keluar** dari menu untuk benar-benar berhenti.
- **Tema**: menu kanan atas → **Tema** menyediakan *Default*, *Gelap*,
  *Neobrutalism*, *Neobrutalism Dark*, dan *Whatsapp*. Pilihan disimpan di
  `~/.config/wachat/settings.json`.
- **Quick Chat** (khusus aplikasi ini, bukan fitur WhatsApp):
  - **Pesan cepat**: tombol bintang di kotak tulis (dekat lampiran) membuka
    daftar template; memilih satu langsung mengisi dan mengirimnya.
  - **Balasan otomatis**: balasan yang dikirim otomatis saat pesan baru masuk.
    Ada balasan bawaan untuk pengirim yang bukan kontak, dan aturan khusus per
    obrolan (menu tiga titik tiap percakapan → **Balasan otomatis...**).
  - Kelola pesan cepat dan balasan otomatis dari menu kanan atas → **Quick
    Chat...** (`Ctrl+Shift+Q`). Semuanya tersimpan di `settings.json`.

**Sudah pernah menautkan sebelum pembaruan ini?** Riwayat hanya dikirim
saat perangkat *baru* ditautkan, jadi daftar chat bisa kosong. Bila itu
terjadi, aplikasi menampilkan tombol **Tautkan ulang** (atau menu akun →
✕ pada akun → *Putuskan tautan…*). Setelah diputuskan, scan QR sekali lagi
dan riwayat akan diimpor. Percakapan yang sudah tersimpan tidak dihapus.

Uji logika tanpa membuka jendela (tidak memakai data aplikasi):

```bash
python3 tools/smoke_test.py      # storage, routing kirim, unread, riwayat
python3 tools/order_test.py      # urutan daftar tetap terbaru-dulu
python3 tools/contacts_test.py   # kontak tak membaca ulang buku telepon sesi
python3 tools/contacts_cache_test.py  # cache kontak menjawab seketika
python3 tools/quickchat_test.py  # pesan cepat + balasan otomatis
```

## Konfigurasi

Akun tersimpan di `~/.config/wachat/config.toml`. Menambah lewat menu sudah
cukup; bentuk manualnya:

```toml
[[account]]
id = "wa-utama"
label = "Nomor 1"
backend = "neonize"
session = "wa-utama"   # nama berkas sesi neonize
color = "#3584e4"
```

- `session` menentukan berkas sesi di
  `~/.local/share/wachat/sessions/`. Satu nomor = satu berkas sesi.
  Jangan memakai `session` yang sama untuk dua akun.
- `enabled = false` membuat akun tetap terdaftar tetapi tidak dihubungkan.
- Database ada di `~/.local/share/wachat/wachat.db`.

Sesi WhatsApp yang sudah tertaut akan tersambung ulang otomatis saat
aplikasi dibuka; QR hanya muncul bila sesi belum ada atau sudah tidak valid.

## Struktur

```
wachat/
├── run.sh                  # cek dependensi lalu jalankan
├── setup.sh                # buat .venv + pasang neonize & qrcode
├── requirements.txt        # catatan dependensi (GTK dari apt)
├── packaging/              # .desktop, metainfo AppStream, skrip build .deb/AppImage
├── tools/
│   ├── smoke_test.py     # uji logika tanpa GUI (akun uji internal)
│   ├── order_test.py     # urutan daftar chat
│   ├── contacts_test.py  # kontak tanpa membaca ulang sesi
│   ├── contacts_cache_test.py  # cache kontak stale-while-revalidate
│   ├── quickchat_test.py # pesan cepat + balasan otomatis
│   └── tray_test.py      # ikon tray (butuh sesi D-Bus)
└── wachat/
    ├── assets/           # ikon aplikasi
    ├── app.py              # Adw.Application, CSS tema, aksi menu
    ├── window.py           # header, filter akun, split view, dialog QR
    ├── account_manager.py  # penggabungan, routing kirim, sinyal ke UI
    ├── models.py           # Conversation, Contact & Message (GObject)
    ├── storage.py          # SQLite: accounts, conversations, messages
    ├── config.py           # config.toml, settings.json, path XDG
    ├── quickchat.py        # logika pesan cepat + balasan otomatis
    ├── accounts/
    │   ├── base.py         # antarmuka Account + IncomingMessage
    │   └── neonize_backend.py
    └── ui/
        ├── add_account.py  # dialog tambah akun
        ├── relink.py       # dialog putuskan & tautkan ulang
        ├── chat_list.py    # daftar gabungan + filter + badge unread
        ├── chat_view.py    # header, gelembung, kotak tulis
        ├── contacts.py     # pemilih kontak malas (dipakai dialog Obrolan Baru)
        ├── new_chat.py     # dialog obrolan baru
        ├── quick_chat.py   # dialog Quick Chat (pesan cepat + balasan otomatis)
        ├── theme.py        # CSS tema (Default/Gelap/Neobrutalism/Whatsapp)
        ├── tray.py         # ikon tray StatusNotifierItem
        ├── avatar.py       # avatar inisial + titik warna akun
        └── format.py
```

### Keputusan desain

- **Kunci percakapan** adalah `(account_id, chat_jid)`. Kontak yang sama
  di dua nomor tampil sebagai dua thread terpisah.
- **Satu ListStore** untuk semua akun. Urutan dijaga manual berdasarkan
  `timestamp`, sehingga UI tidak perlu tahu asal akun.
- **Satu SQLite** dengan `account_id` di setiap tabel.
- **Threading**: callback backend boleh datang dari thread mana pun.
  `AccountManager` memasukkannya ke antrean yang dibangunkan oleh pipe, lalu
  semua akses GTK/SQLite terjadi di main loop. Daftar kontak untuk dialog
  juga dimuat di thread latar belakang agar UI tidak membeku.
- **Daftar chat ringan**: perubahan `ListStore` (impor riwayat, pesan masuk)
  digabung lewat idle sehingga satu putaran main loop hanya menyusun ulang
  daftar sekali, bukan sekali per percakapan. Dialog Obrolan Baru/Kontak
  memakai cache kontak *stale-while-revalidate*: cache dibangun di latar
  belakang saat aplikasi mulai, lalu dialog selalu memakai data yang ada
  seketika sambil menyegarkan diam-diam. Berkas sesi hanya dibaca ulang saat
  snapshot kontak masih kosong (pra-sync). Baris kontak disisipkan per batch
  (`splice`) dan memakai atribut Python biasa, bukan `GObject.Property`
  (menetapkan property GObject ~6x lebih lambat untuk ribuan kontak: ~244ms
  vs ~39ms per 5.000 item). Bila penyegaran tidak mengubah apa pun, daftar
  tidak dibangun ulang sehingga tidak berkedip. Dialog Kontak memakai model
  `Gio.ListModel` kustom yang hanya membuat objek baris saat benar-benar
  dirender, jadi membuka dialog tidak lagi bergantung pada jumlah kontak.
- **Pesan optimistis**: pesan keluar langsung tampil sebagai `pending`,
  lalu `sent`/`failed`. Gema pesan sendiri dari server dicocokkan dengan
  pesan pending supaya tidak dobel.

## Catatan penting soal neonize

Diuji dengan **neonize 0.12.4**. Yang perlu diketahui:

- Ini protokol tidak resmi. Nomor berisiko dibatasi atau diblokir.
- Panggilan suara/video tidak didukung.
- Media (gambar, dokumen, stiker, voice note) belum ditangani; hanya teks.
  neonize akan memberi peringatan soal `ffmpeg` — tidak berpengaruh selama
  hanya mengirim teks.
- Kode QR berganti berkala; dialog QR otomatis diperbarui, dan ditutup
  begitu akun berhasil terhubung.
- Riwayat chat awal diimpor dari event `HistorySyncEv` saat penautan baru.
  Pesan yang bukan teks dilewati; daftar chat tetap muncul.
- Nama grup diambil lewat `get_group_info` saat pesan grup pertama datang.
- Foto profil chat diambil dari WhatsApp (`get_profile_picture`) di latar
  belakang, diperkecil ke 128 px, lalu disimpan di tabel `avatars` supaya
  langsung tampil saat aplikasi dibuka lagi. Chat tanpa foto memakai
  inisial berwarna.

## Belum termasuk

- Notifikasi desktop dan badge di dock.
- Pencarian pesan/kontak, arsip, pin.
- Media, balasan (quote), reaksi, status centang.
- Enkripsi lokal database.

## Lisensi

Wachat dirilis dengan lisensi MIT. Lihat [LICENSE](LICENSE).

Wachat adalah klien tidak resmi dan tidak berafiliasi dengan WhatsApp LLC
maupun Meta Platforms, Inc.
