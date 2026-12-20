# connect-tablet

Share a Linux laptop keyboard with a tablet over Bluetooth Low Energy HID, then switch back to the laptop with **Ctrl+Alt+K**.

The adapter starts in **laptop mode**. Typing stays on this computer until you press the switch. In tablet mode the selected devices are grabbed, so keystrokes go to the tablet only.

Recommended setup: share the keyboard only, leave the laptop trackpad on the laptop, and pair a Bluetooth mouse directly to the tablet.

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
2. Type on the laptop as usual. The tablet does **not** receive keys yet.
3. Press **Ctrl+Alt+K**, then release the keys. The keyboard moves to the tablet.
4. Press **Ctrl+Alt+K** again to bring the keyboard back to the laptop.

If the tablet disconnects while tablet mode is on, input returns to the laptop automatically.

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

**Keys type on the laptop and not the tablet**  
The adapter is still in laptop mode. Press **Ctrl+Alt+K** after the tablet is connected.

**Keys type on both machines**  
Tablet mode did not grab the keyboard. Run `connect-tablet --check` and confirm the keyboard device is writable.

**Tablet connects but no keys appear**  
Forget the device on the tablet and pair again.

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

## Development

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
PYTHONPATH=src python3 -m connect_tablet --list-devices
```

## License

MIT. See [LICENSE](LICENSE) and [NOTICE](NOTICE).

Bluetooth HID-over-GATT support is derived from [bt-keyboard-adapter](https://github.com/gwyntel/bt-keyboard-adapter) by GwynTel.
