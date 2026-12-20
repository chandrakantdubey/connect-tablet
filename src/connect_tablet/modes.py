"""Input-sharing modes and CLI selection."""

import sys

from .log import section

MODE_ALIASES = {
    "1": "keyboard",
    "keyboard": "keyboard",
    "kbd": "keyboard",
    "2": "keyboard-trackpad",
    "keyboard-trackpad": "keyboard-trackpad",
    "trackpad": "keyboard-trackpad",
    "3": "keyboard-mouse",
    "keyboard-mouse": "keyboard-mouse",
    "mouse": "keyboard-mouse",
    "4": "all",
    "all": "all",
    "keyboard-both": "all",
}

MODE_HELP = {
    "keyboard": "Keyboard only. Laptop trackpad stays here; pair a Bluetooth mouse to the tablet.",
    "keyboard-trackpad": "Keyboard and laptop trackpad control the tablet.",
    "keyboard-mouse": "Keyboard and the laptop relative mouse device control the tablet.",
    "all": "Keyboard, relative mouse, and trackpad. Pointer motion can feel jumpy.",
}


def normalize_mode(value):
    if value is None:
        return None
    return MODE_ALIASES.get(str(value).strip().lower())


def select_mode(requested, stdin=None):
    """Return a mode name. Prompt on a TTY when --mode is omitted."""
    stdin = sys.stdin if stdin is None else stdin
    if requested:
        mode = normalize_mode(requested)
        if not mode:
            raise ValueError(
                f"unknown mode {requested!r}; use keyboard, keyboard-trackpad, "
                "keyboard-mouse, or all"
            )
        return mode
    if not stdin.isatty():
        return "keyboard"

    section("Select input mode")
    print("  1. Keyboard only")
    print("     Laptop trackpad stays on this computer.")
    print("     Pair your Bluetooth mouse directly to the tablet.")
    print("  2. Keyboard + trackpad")
    print("     Laptop trackpad moves the tablet pointer.")
    print("  3. Keyboard + mouse")
    print("     Uses the laptop relative mouse device.")
    print("  4. Keyboard + mouse + trackpad")
    print("     Combined pointer mode; often hard to control.")
    print()
    while True:
        try:
            choice = input("  Choice [1]: ").strip() or "1"
        except EOFError:
            return "keyboard"
        mode = normalize_mode(choice)
        if mode:
            return mode
        print("  Enter 1, 2, 3, or 4.")


def apply_mode(mode, mouse_path, touchpad_path):
    if mode == "keyboard":
        return None, None
    if mode == "keyboard-trackpad":
        return None, touchpad_path
    if mode == "keyboard-mouse":
        return mouse_path, None
    if mode == "all":
        return mouse_path, touchpad_path
    raise ValueError(f"unknown mode {mode!r}")
