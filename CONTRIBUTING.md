# Contributing to connect-tablet

Thank you for helping improve `connect-tablet`.

## Development setup

Install system dependencies:

- Fedora: `sudo dnf install python3-dbus python3-gobject bluez`
- Debian/Ubuntu: `sudo apt install python3-dbus python3-gi bluez`

Run from the source tree without installing:

```bash
./bin/connect-tablet --check
./bin/connect-tablet --list-devices
./bin/connect-tablet --mode keyboard --debug
```

## Running tests

```bash
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

## Pull requests

- Keep changes focused and small.
- Add or update unit tests for behavioral changes in `capture.py`, `hid.py`, `devices.py`, or `modes.py`.
- Note any tablet/Android/BlueZ version you tested with when changing GATT or HID report code.
- Remember that HID-over-GATT hosts cache the Report Map at bond time; call out when users need to forget and re-pair.
