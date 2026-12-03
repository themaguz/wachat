# Publishing to GitHub

This document contains copy-paste text for the repository page and the
release, plus the list of files that need to be uploaded.

---

## 1. Repository settings

**Repository name**: `wachat`

**Description (About field, max ~350 characters)**:

> Multi-account WhatsApp client for Linux (GTK4 + libadwaita). All numbers
> in a single chat list, per-account color rings, real-time contact presence,
> quick replies, auto-replies, and five themes. Data stays local. Unofficial
> client.

**Website**: (leave empty, or point to the Releases page)

**Topics**:

```
whatsapp whatsapp-client gtk4 libadwaita python linux desktop-app
multi-account adwaita gnome neonize chat appimage debian-package
```

---

## 2. Files uploaded to the repository

Upload the **contents of the project folder** `~/Applications/wachat`, not
its parent directory. What belongs in the repo:

```
wachat/
├── LICENSE
├── README.md
├── .gitignore
├── requirements.txt
├── run.sh
├── setup.sh
├── wachat/                 # application code
├── packaging/              # .desktop, AppStream metainfo, build scripts
├── tools/                  # logic test scripts
├── docs/                   # this document
├── wachat.svg
└── wachat_notif.svg
```

**Do not** include (already in `.gitignore`):

```
.venv/          # local virtualenv, ~130 MB
build/          # temporary build output
dist/           # .deb / AppImage packages
__pycache__/    # bytecode cache
*.db*           # local databases
```

> The `.deb` and `.AppImage` packages are **not** committed to the repo.
> Upload them as **Release assets** (binary attachments), not as files in
> the Git history.

Short commands:

```bash
cd ~/Applications/wachat
git init
git add .
git commit -m "Wachat 0.6.0: first public release"
git branch -M main
git remote add origin https://github.com/themaguz/wachat.git
git push -u origin main
```

---

## 3. Repository identity

Target repository: `https://github.com/themaguz/wachat` (public). Every link
in `README.md`, `packaging/id.wachat.Wachat.metainfo.xml`, and `Homepage` in
`packaging/build.sh` already points there.

If the project ever moves to another account or organization, change those
three places and rebuild with:

```bash
WACHAT_HOMEPAGE=https://github.com/NEW-NAME/wachat ./packaging/build.sh
```

Also update the `Maintainer` email in `packaging/build.sh` if needed.

---

## 4. Release notes

**Tag**: `v0.6.0`
**Title**: `Wachat v0.6.0 — First public release`

**Description (ready to paste)**:

```markdown
The first public release of Wachat: a multi-account WhatsApp client for Linux.

### What's new

- **One chat list for all accounts.** No need to switch numbers; auto-replies
  are sent through the account that owns the conversation.
- **Color ring account markers** on avatars, matching each account's profile
  color.
- **Real-time status** in the header: number of connected accounts, number of
  contacts actually online right now, and unread messages.
- **Manage accounts from the account dropdown**: add, edit name/color,
  disconnect, or delete an account.
- **Quick replies and auto-replies** per conversation.
- **Five themes**: Default, Dark, Neobrutalism, Neobrutalism Dark, Whatsapp.
- **About & Legal dialogs** that explain the unofficial-client status.
- All data is stored locally (`~/.config/wachat`, `~/.local/share/wachat`).

### Downloads

| File | Notes |
| --- | --- |
| `wachat_0.6.0_amd64.deb` | Debian / Ubuntu / Linux Mint. Python dependencies are bundled. |
| `Wachat-0.6.0-x86_64.AppImage` | Portable. Requires Python 3.12 + GTK 4 + libadwaita on the host. |
| `SHA256SUMS` | Checksums to verify your download. |

### Installation

```bash
# Debian/Ubuntu/Mint
sudo apt install ./wachat_0.6.0_amd64.deb

# AppImage
chmod +x Wachat-0.6.0-x86_64.AppImage
./Wachat-0.6.0-x86_64.AppImage
```

### Disclaimer

Wachat is an unofficial client and is not affiliated with WhatsApp LLC or
Meta Platforms, Inc. Using third-party clients may violate the WhatsApp Terms
of Service and risks your number being rate-limited or banned. Use at your
own risk.
```

**Attached assets**: three files from `dist/` (`*.deb`, `*.AppImage`,
`SHA256SUMS`).

---

## 5. Publishing the release

The agent cannot authenticate to GitHub, so pushing and releasing is done
from your own machine. Either use the GitHub CLI:

```bash
cd ~/Applications/wachat
git push origin main

gh release create v0.6.0 \
  dist/wachat_0.6.0_amd64.deb \
  dist/Wachat-0.6.0-x86_64.AppImage \
  dist/SHA256SUMS \
  --title "Wachat v0.6.0 — First public release" \
  --notes-file docs/RELEASE_NOTES.md
```

Or use the helper script, which only needs a Personal Access Token:

```bash
cd ~/Applications/wachat
GH_TOKEN=<your-pat> ./packaging/publish-release.sh
```

---

## 6. Checklist

- [x] Repository links point to `themaguz/wachat`
- [x] `LICENSE` present (MIT)
- [x] Source code pushed to `main`
- [ ] Tag `v0.6.0` created and Release published
- [ ] `.deb` + `.AppImage` + `SHA256SUMS` attached to the Release
- [ ] Real application screenshots added (not yet in the repo)