# connect-tablet

[![CI](https://github.com/chandrakantdubey/connect-tablet/actions/workflows/ci.yml/badge.svg)](https://github.com/chandrakantdubey/connect-tablet/actions/workflows/ci.yml)

Share a Linux laptop keyboard with a tablet over Bluetooth Low Energy HID, then switch back to the laptop with **Ctrl+Alt+K**.

The adapter starts in **laptop mode**. Typing stays on this computer until you press the switch. In tablet mode the selected devices are grabbed, so keystrokes go to the tablet only.

Recommended setup: share the keyboard only, leave the laptop trackpad on the laptop, and pair a Bluetooth mouse directly to the tablet.

## Quick start

```bash
git clone https://github.com/chandrakantdubey/connect-tablet.git
cd connect-tablet
./scripts/install.sh
```

Log out and back in once so input-device permissions apply, then:

```bash
connect-tablet --check
connect-tablet --mode keyboard
```

On your tablet, pair **connect-tablet** in Bluetooth settings. Once the terminal prints `BLE HID keyboard input notifications SUBSCRIBED`, press **Ctrl+Alt+K** (then release) to type on the tablet. Press **Ctrl+Alt+K** again to return to your laptop.

## Features

- BLE HID keyboard and optional mouse/trackpad forwarding
- Exclusive switch: **Ctrl+Alt+K** (Scroll Lock also works if the keyboard has it)
- Starts in laptop mode so this machine keeps the keyboard
- CLI menu for keyboard-only, trackpad, mouse, or combined pointer modes
- Automatic return to laptop mode if the tablet disconnects
- Single-instance lock, grab cleanup on exit, and a `--check` command
- Just Works pairing through BlueZ

## Requirements

- Linux with BlueZ 5.50+
- Python 3.9+
- `python3-dbus` and PyGObject
- A Bluetooth adapter with LE peripheral support
- Read/write access to the keyboard `/dev/input/event*` node

Fedora:

```bash
sudo dnf install python3-dbus python3-gobject bluez
```

Debian/Ubuntu:

```bash
sudo apt install python3-dbus python3-gi bluez
```

## Install

From the repository root:

```bash
./scripts/install.sh
```

Then log out and back in. The installer adds your user to the `input` group and installs a udev rule so the desktop session can grab the keyboard.

You can also run it from the source tree without installing:

```bash
./bin/connect-tablet --check
```

## Usage

```bash
connect-tablet
```

On a terminal, the program asks which devices to share:

1. Keyboard only
2. Keyboard + trackpad
3. Keyboard + mouse
4. Keyboard + mouse + trackpad

Skip the menu:

```bash
connect-tablet --mode keyboard
connect-tablet --mode keyboard-trackpad
connect-tablet --mode keyboard-mouse
connect-tablet --mode all
```

Useful checks:

```bash
connect-tablet --list-devices
connect-tablet --check
connect-tablet --help
```

### Switch keys

1. Start `connect-tablet` and pair/connect it from the tablet Bluetooth settings.
2. Wait until the log prints:
   `BLE HID keyboard input notifications SUBSCRIBED`
3. Type on the laptop as usual. The tablet does **not** receive keys yet.
4. Press **Ctrl+Alt+K**, then release the keys. The keyboard moves to the tablet.
5. Press **Ctrl+Alt+K** again to bring the keyboard back to the laptop.

By default, `connect-tablet` refuses to grab the laptop keyboard until the tablet has subscribed to BLE HID notifications, so you cannot lock yourself out of typing on both devices. Use `--allow-unsubscribed` only for local testing.

If the tablet disconnects or unsubscribes while tablet mode is on, input returns to the laptop automatically.

### Pairing

1. Start `connect-tablet`.
2. On the tablet, open Bluetooth settings and pair `connect-tablet`.
3. If an older `crackedbook-kbd` bond exists, forget it first. Android caches the HID report map at bond time.

To keep the previous advertised name:

```bash
connect-tablet --mode keyboard --alias crackedbook-kbd
```

## systemd user service

After `pip install` or `./scripts/install.sh`:

```bash
mkdir -p ~/.config/systemd/user
cp systemd/connect-tablet.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now connect-tablet.service
```

The service uses keyboard-only mode and does not show the interactive menu.

## Troubleshooting

**Tablet connects (`Connected: yes`) but no keys appear / `StartNotify` never logs**  
Dual-mode Android tablets (such as the Moto Pad 60 Neo) can stay connected over classic Bluetooth (BR/EDR for audio/AVRCP) while BLE HID is not connected (`LE.Connected: no`). Run `bluetoothctl info <MAC>` to confirm, forget the old pairing on both the tablet and laptop (`bluetoothctl remove <MAC>`), then pair again while `connect-tablet` is running.

**`Tablet HID is not subscribed yet — staying in laptop mode`**  
`connect-tablet` saw that the tablet has not enabled HID keyboard notifications yet and kept the keyboard on the laptop. Check `connect-tablet --debug` to see GATT reads/writes and `StartNotify` events.

**Keys type on the laptop and not the tablet**  
The adapter is still in laptop mode. Press **Ctrl+Alt+K** after you see `BLE HID keyboard input notifications SUBSCRIBED`.

**Permission denied on `/dev/input/event*`**  
Run `./scripts/install.sh`, then log out and back in.

**`connect-tablet is already running`**  
Stop the other instance first. Only one adapter can own the Bluetooth HID advertisement.

## Project layout

```
src/connect_tablet/   application package
bin/connect-tablet    source-tree launcher
scripts/install.sh    Fedora/Debian installer
udev/                 input-device access rule
systemd/              optional user service
tests/                unit tests
```

## Tested devices

| Laptop / OS | BlueZ | Tablet | Status |
| --- | --- | --- | --- |
| Fedora Linux | 5.88 | Moto Pad 60 Neo (Android) | Working (keyboard over BLE HID) |

If you test on another distro or tablet, feel free to open a PR to add it.

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m connect_tablet --list-devices
```

See [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## License

MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

Bluetooth HID-over-GATT support is derived from [bt-keyboard-adapter](https://github.com/gwyntel/bt-keyboard-adapter) by GwynTel.
