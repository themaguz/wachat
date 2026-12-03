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