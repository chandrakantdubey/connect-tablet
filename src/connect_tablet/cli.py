"""Command-line interface for connect-tablet."""

import argparse
import os
import sys

from . import __version__
from .devices import autodetect_devices, describe_devices
from .log import log, section
from .modes import MODE_HELP, apply_mode, select_mode


def build_parser(detected_kbd, detected_mouse, detected_touchpad):
    parser = argparse.ArgumentParser(
        prog="connect-tablet",
        description="Share this Linux keyboard with a tablet over Bluetooth, "
        "and switch back with Ctrl+Alt+K.",
    )
    parser.add_argument("--version", action="version", version=f"connect-tablet {__version__}")
    parser.add_argument(
        "--mode",
        default="",
        help="keyboard | keyboard-trackpad | keyboard-mouse | all "
        "(default: ask on a terminal, otherwise keyboard)",
    )
    parser.add_argument(
        "--input",
        default=detected_kbd or "",
        help="evdev keyboard device (default: autodetect)",
    )
    parser.add_argument(
        "--mouse",
        default=detected_mouse or "",
        help="evdev relative mouse device (default: autodetect)",
    )
    parser.add_argument(
        "--touchpad",
        default=detected_touchpad or "",
        help="evdev touchpad device (default: autodetect)",
    )
    parser.add_argument(
        "--alias",
        default="connect-tablet",
        help="Bluetooth advertised name (default: connect-tablet)",
    )
    parser.add_argument(
        "--start-tablet",
        action="store_true",
        help="start with the selected devices grabbed for the tablet",
    )
    parser.add_argument(
        "--allow-unsubscribed",
        action="store_true",
        help="allow entering tablet mode before the tablet subscribes to BLE HID notifications",
    )
    parser.add_argument("--debug", action="store_true", help="log HID reports and GATT reads/writes")
    parser.add_argument(
        "--list-devices",
        action="store_true",
        help="list input devices and exit",
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="check Bluetooth, permissions, and devices, then exit",
    )
    return parser


def list_devices():
    section("Input devices")
    keyboard, mouse, touchpad = autodetect_devices()
    for row in describe_devices():
        marks = []
        if row["event"] == keyboard:
            marks.append("keyboard")
        if row["event"] == mouse:
            marks.append("mouse")
        if row["event"] == touchpad:
            marks.append("touchpad")
        suffix = f"  [{', '.join(marks)}]" if marks else ""
        log(f"  {row['event']:20} {row['name']}{suffix}")
    log()
    log(f"  Selected keyboard: {keyboard or '(none)'}")
    log(f"  Selected mouse:    {mouse or '(none)'}")
    log(f"  Selected touchpad: {touchpad or '(none)'}")
    return 0 if keyboard else 1


def check_environment(keyboard_path):
    section("Environment check")
    ok = True

    try:
        import dbus
        from gi.repository import GLib  # noqa: F401
    except ImportError as exc:
        log(f"  FAIL  Python Bluetooth dependencies: {exc}")
        log("        Fedora: sudo dnf install python3-dbus python3-gobject bluez")
        log("        Debian: sudo apt install python3-dbus python3-gi bluez")
        return 1

    try:
        bus = dbus.SystemBus()
        adapter = bus.get_object("org.bluez", "/org/bluez/hci0")
        props = dbus.Interface(adapter, "org.freedesktop.DBus.Properties")
        addr = str(props.Get("org.bluez.Adapter1", "Address"))
        alias = str(props.Get("org.bluez.Adapter1", "Alias"))
        powered = bool(props.Get("org.bluez.Adapter1", "Powered"))
        log(f"  OK    Bluetooth adapter {addr} alias={alias!r} powered={powered}")
        if not powered:
            ok = False
            log("  FAIL  Bluetooth adapter is powered off")
        try:
            roles = [str(r) for r in props.Get("org.bluez.Adapter1", "Roles")]
            if "peripheral" in roles:
                log(f"  OK    LE peripheral role supported (roles={', '.join(roles)})")
            else:
                ok = False
                log(f"  FAIL  LE peripheral role missing (roles={', '.join(roles)})")
        except Exception:
            pass
        try:
            adv_supported = int(props.Get("org.bluez.LEAdvertisingManager1", "SupportedInstances"))
            adv_active = int(props.Get("org.bluez.LEAdvertisingManager1", "ActiveInstances"))
            log(f"  OK    LE advertising instances: active={adv_active}, free={adv_supported}")
        except Exception:
            pass
        try:
            om = dbus.Interface(
                bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager"
            )
            objects = om.GetManagedObjects()
            for path, ifaces in sorted(objects.items()):
                dev = ifaces.get("org.bluez.Device1")
                if not dev or not bool(dev.get("Paired", False)):
                    continue
                name = str(dev.get("Alias") or dev.get("Name") or path)
                connected = bool(dev.get("Connected", False))
                bonded = bool(dev.get("Bonded", False))
                log(f"  INFO  Paired device: {name} connected={connected} bonded={bonded}")
        except Exception:
            pass
    except Exception as exc:
        ok = False
        log(f"  FAIL  Cannot reach BlueZ adapter hci0: {exc}")

    if not keyboard_path:
        ok = False
        log("  FAIL  No keyboard device detected")
    elif not os.access(keyboard_path, os.R_OK | os.W_OK):
        ok = False
        log(f"  FAIL  No read/write access to {keyboard_path}")
        log("        Run ./scripts/install.sh, then log out and back in.")
    else:
        log(f"  OK    Keyboard {keyboard_path} is accessible")

    log("  OK" if ok else "  One or more checks failed")
    return 0 if ok else 1


def main(argv=None):
    detected_kbd, detected_mouse, detected_touchpad = autodetect_devices()
    parser = build_parser(detected_kbd, detected_mouse, detected_touchpad)
    args = parser.parse_args(argv)

    if args.list_devices:
        return list_devices()
    if args.check:
        return check_environment(args.input or detected_kbd)

    try:
        mode = select_mode(args.mode)
    except ValueError as exc:
        log(f"FATAL: {exc}")
        return 1

    mouse_path, touchpad_path = apply_mode(
        mode, args.mouse or None, args.touchpad or None
    )
    if not args.input:
        log("FATAL: no keyboard device found. Use --list-devices or --input.")
        return 1

    from .hid import run_adapter

    return run_adapter(
        keyboard_path=args.input,
        mouse_path=mouse_path,
        touchpad_path=touchpad_path,
        alias=args.alias,
        mode=mode,
        mode_help=MODE_HELP[mode],
        start_tablet=args.start_tablet,
        debug=args.debug,
        allow_unsubscribed=args.allow_unsubscribed,
    )


def entrypoint():
    sys.exit(main())


if __name__ == "__main__":
    entrypoint()
