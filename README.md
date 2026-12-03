# Wachat

A multi-account WhatsApp client for Linux desktop, in the spirit of Pidgin:
**one conversation list** for every linked number, with a color ring per
account. Replies are always sent through the account that owns the
conversation, so there is no risk of answering from the wrong number.

No demo chats. The list only contains real messages from the WhatsApp accounts
you link.

## Download

Get the latest installers from the [Releases page](https://github.com/themaguz/wachat/releases).
Direct links for the current version (v0.6.0):

| Package | Download | Notes |
| --- | --- | --- |
| Debian / Ubuntu / Mint | **[wachat_0.6.0_amd64.deb](https://github.com/themaguz/wachat/releases/download/v0.6.0/wachat_0.6.0_amd64.deb)** | Python dependencies bundled. |
| Portable (AppImage) | **[Wachat-0.6.0-x86_64.AppImage](https://github.com/themaguz/wachat/releases/download/v0.6.0/Wachat-0.6.0-x86_64.AppImage)** | Requires Python 3.12 + GTK 4 + libadwaita on the host. |
| Checksums | **[SHA256SUMS](https://github.com/themaguz/wachat/releases/download/v0.6.0/SHA256SUMS)** | Verify your download. |

> If the links return 404, the v0.6.0 release has not been published yet —
> check the [Releases page](https://github.com/themaguz/wachat/releases).

## Installation

**Debian / Ubuntu / Linux Mint** — after downloading the `.deb`:

```bash
sudo apt install ./wachat_0.6.0_amd64.deb
```

**AppImage** — portable, nothing to install:

```bash
chmod +x Wachat-0.6.0-x86_64.AppImage
./Wachat-0.6.0-x86_64.AppImage
```

To build the packages yourself:

```bash
./packaging/build.sh          # output in dist/
```

## Architecture

```
UI (GTK4 + libadwaita)
   │  only knows generic Conversation and Message
   ▼
AccountManager  ──► Gio.ListStore (merged list, newest first)
   ├── Account(number 1) ──► neonize ──► WhatsApp
   ├── Account(number 2) ──► neonize ──► WhatsApp
   └── (later: other protocols)
   │
   ▼
SQLite (single DB, account_id column on every table)
```

## Running from source

Install the GTK4 bindings once:

```bash
sudo apt install python3-gi gir1.2-gtk-4.0 gir1.2-adw-1
```

Prepare the WhatsApp dependencies (creates `.venv` and installs neonize):

```bash
cd ~/Applications/wachat
./setup.sh
```

Run:

```bash
./run.sh
```

On first launch there are no accounts. Click **Tambah akun WhatsApp** in the
middle of the window (or the top-right menu → *Tambah akun WhatsApp*), give it
a name, then scan the QR code:

**WhatsApp on your phone → Linked devices → Link a device.**

Once linked, real messages and conversations appear in the list. WhatsApp
sends chat history shortly after linking (usually < 30 seconds); the app shows
"Menyinkronkan riwayat chat..." while it waits. Add a second number the same
way; both show up in one list with different color rings.

## Features

- **New Chat** (`Ctrl+N`) opens the contact picker instantly: the contact list
  is cached and refreshed quietly in the background, so you never wait for the
  address book even with thousands of entries. The list is also *lazy*
  (`Gtk.ListView` + a virtual model): only visible rows are created, the rest
  appear as you scroll. The dialog has a close button (✕) in the top right to
  cancel.
- **Account management from the account menu**: the account button in the top
  right opens a filter picker (*All accounts* or a single account) together
  with per-account actions. Press the ✕ icon next to an account to **Edit
  account** (name & color), **Unlink**, or **Delete account**. **Add WhatsApp
  account...** lives in the same menu.
- **Real-time status**: the window title shows `Wachat v<version>` and a
  subtitle such as *Terhubung 2 Akun · 10 Kontak sedang Aktif*, computed from
  the presence of contacts that are actually online — not from your own
  account state. An *unread* counter is appended when there are unread
  messages.
- **Account ring on avatars**: avatars in the chat list and chat header use a
  colored ring (border) matching the account color, so conversations from
  different numbers are easy to tell apart at a glance.
- **Close to tray**: pressing the window close button does not quit the app.
  Wachat keeps running in the tray; click the icon to reopen it, or choose
  **Keluar** from the menu to really quit.
- **Themes**: top-right menu → **Tema** offers *Default*, *Gelap*,
  *Neobrutalism*, *Neobrutalism Dark*, and *Whatsapp*. The choice is stored in
  `~/.config/wachat/settings.json`.
- **Quick Chat** (specific to this app, not a WhatsApp feature):
  - **Quick messages**: the star button in the composer (next to the
    attachment button) opens a template list; picking one fills and sends it
    immediately.
  - **Auto replies**: messages sent automatically when a new message arrives.
    There is a built-in reply for senders who are not contacts, plus
    per-conversation rules (three-dot menu on each chat → **Balasan
    otomatis...**).
  - Manage quick messages and auto replies from the top-right menu → **Quick
    Chat...** (`Ctrl+Shift+Q`). Everything is stored in `settings.json`.

**Linked before this update?** History is only delivered when a device is
*newly* linked, so the chat list can be empty. If that happens, the app shows a
**Tautkan ulang** button (or the account menu → ✕ on the account → *Putuskan
tautan...*). Unlink, scan the QR code once more, and history is imported.
Conversations you already have are not deleted.

Test the logic without opening a window (does not touch your app data):

```bash
python3 tools/smoke_test.py      # storage, send routing, unread, history
python3 tools/order_test.py      # list stays newest-first
python3 tools/contacts_test.py   # contacts are not re-read per session
python3 tools/contacts_cache_test.py  # contact cache answers instantly
python3 tools/quickchat_test.py  # quick messages + auto replies
```

## Configuration

Accounts live in `~/.config/wachat/config.toml`. Adding them through the menu
is enough; the manual form is:

```toml
[[account]]
id = "wa-main"
label = "Number 1"
backend = "neonize"
session = "wa-main"   # neonize session file name
color = "#3584e4"
```

- `session` names the session file under
  `~/.local/share/wachat/sessions/`. One number = one session file. Never
  reuse the same `session` for two accounts.
- `enabled = false` keeps an account registered but does not connect it.
- The database is at `~/.local/share/wachat/wachat.db`.

A linked WhatsApp session reconnects automatically when the app starts; the QR
code only appears when there is no session yet or it is no longer valid.

## Project layout

```
wachat/
├── run.sh                  # check dependencies, then launch
├── setup.sh                # create .venv + install neonize & qrcode
├── requirements.txt        # dependency notes (GTK comes from apt)
├── packaging/              # .desktop, AppStream metainfo, .deb/AppImage build
├── tools/
│   ├── smoke_test.py     # headless logic test (internal test accounts)
│   ├── order_test.py     # chat list ordering
│   ├── contacts_test.py  # contacts without re-reading the session
│   ├── contacts_cache_test.py  # stale-while-revalidate contact cache
│   ├── quickchat_test.py # quick messages + auto replies
│   └── tray_test.py      # tray icon (needs a D-Bus session)
└── wachat/
    ├── assets/           # application icons
    ├── app.py              # Adw.Application, theme CSS, menu actions
    ├── window.py           # header, account filter, split view, QR dialog
    ├── account_manager.py  # merging, send routing, signals to the UI
    ├── models.py           # Conversation, Contact & Message (GObject)
    ├── storage.py          # SQLite: accounts, conversations, messages
    ├── config.py           # config.toml, settings.json, XDG paths
    ├── quickchat.py        # quick message + auto reply logic
    ├── accounts/
    │   ├── base.py         # Account + IncomingMessage interface
    │   └── neonize_backend.py
    └── ui/
        ├── add_account.py  # add account dialog
        ├── relink.py       # unlink & relink dialog
        ├── chat_list.py    # merged list + filter + unread badge
        ├── chat_view.py    # header, bubbles, composer
        ├── contacts.py     # lazy contact picker (used by New Chat)
        ├── new_chat.py     # new chat dialog
        ├── quick_chat.py   # Quick Chat dialog (quick messages + auto replies)
        ├── theme.py        # theme CSS (Default/Dark/Neobrutalism/Whatsapp)
        ├── tray.py         # StatusNotifierItem tray icon
        ├── avatar.py       # initial avatar + account color ring
        └── format.py
```

### Design decisions

- **Conversation key** is `(account_id, chat_jid)`. The same contact on two
  numbers shows up as two separate threads.
- **A single ListStore** for all accounts. Order is maintained manually by
  `timestamp`, so the UI never needs to know which account a row came from.
- **A single SQLite database** with `account_id` on every table.
- **Threading**: backend callbacks may arrive from any thread.
  `AccountManager` pushes them into a queue woken by a pipe, so every GTK and
  SQLite access happens on the main loop. The contact list for dialogs is also
  loaded on a background thread so the UI never freezes.
- **Lightweight chat list**: `ListStore` changes (history import, incoming
  messages) are coalesced through an idle callback, so one main-loop turn
  re-sorts the list once instead of once per conversation. The New Chat /
  Contact dialogs use a *stale-while-revalidate* contact cache: the cache is
  built in the background at startup, then dialogs always render the existing
  data instantly while refreshing quietly. The session file is only re-read
  when the contact snapshot is still empty (pre-sync). Contact rows are
  inserted in batches (`splice`) and use plain Python attributes instead of
  `GObject.Property` (setting a GObject property is ~6x slower for thousands
  of contacts: ~244 ms vs ~39 ms per 5,000 items). If a refresh changes
  nothing, the list is not rebuilt, so there is no flicker. The Contact dialog
  uses a custom `Gio.ListModel` that only creates row objects when actually
  rendered, so opening it no longer depends on the number of contacts.
- **Optimistic messages**: outgoing messages appear immediately as `pending`,
  then `sent`/`failed`. The server echo of your own message is matched against
  the pending message so it never appears twice.

## neonize notes

Tested with **neonize 0.12.4**. Keep in mind:

- This is an unofficial protocol. Your number may be rate-limited or banned.
- Voice/video calls are not supported.
- Media (images, documents, stickers, voice notes) is not handled yet; text
  only. neonize will warn about `ffmpeg` — harmless while sending text.
- The QR code rotates periodically; the QR dialog updates automatically and
  closes once the account connects.
- Initial chat history is imported from `HistorySyncEv` when a device is newly
  linked. Non-text messages are skipped; the chat list still appears.
- Group names are fetched via `get_group_info` when the first group message
  arrives.
- Chat profile pictures are fetched from WhatsApp (`get_profile_picture`) in
  the background, downscaled to 128 px, and stored in the `avatars` table so
  they show instantly on the next launch. Chats without a picture use colored
  initials.

## Not included (yet)

- Desktop notifications and dock badges.
- Message/contact search, archive, pin.
- Media, quoting, reactions, delivery/read ticks.
- Local database encryption.
- Localization: interface strings are currently Indonesian only.

## License

Wachat is released under the MIT license. See [LICENSE](LICENSE).

Wachat is an unofficial client and is not affiliated with WhatsApp LLC or
Meta Platforms, Inc.