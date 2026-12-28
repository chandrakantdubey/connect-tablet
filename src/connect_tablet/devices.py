"""Discover Linux evdev keyboard, mouse, and touchpad nodes."""

SKIP_NAME_TOKENS = (
    "button",
    "video bus",
    "speaker",
    "hdmi",
    "headphone",
    "headset",
    "lid switch",
    "avrcp",
)


def parse_input_devices(path="/proc/bus/input/devices"):
    devices = []
    current = {}
    with open(path) as fh:
        for raw in fh:
            line = raw.rstrip("\n")
            if not line:
                if current:
                    devices.append(current)
                current = {}
                continue
            if line.startswith("N: Name="):
                current["name"] = line.split("=", 1)[1].strip().strip('"')
            elif line.startswith("H: Handlers="):
                current["handlers"] = line.split("=", 1)[1].strip()
            elif line.startswith("B: EV="):
                current["ev"] = line.split("=", 1)[1].strip()
            elif line.startswith("B: REL="):
                current["rel"] = line.split("=", 1)[1].strip()
            elif line.startswith("B: ABS="):
                current["abs"] = line.split("=", 1)[1].strip()
        if current:
            devices.append(current)
    for dev in devices:
        event = None
        for handler in dev.get("handlers", "").split():
            if handler.startswith("event"):
                event = "/dev/input/" + handler
                break
        dev["event"] = event
    return devices


def autodetect_devices(devices=None):
    """Return (keyboard, mouse, touchpad) event paths."""
    keyboard = mouse = touchpad = None
    for dev in devices if devices is not None else parse_input_devices():
        path = dev.get("event")
        if not path:
            continue
        name = dev.get("name", "")
        lname = name.lower()
        handlers = dev.get("handlers", "").split()
        if any(token in lname for token in SKIP_NAME_TOKENS):
            continue
        if "touchpad" in lname:
            touchpad = path
            continue
        if "mouse" in handlers or ("mouse" in lname and "touchpad" not in lname):
            if mouse is None:
                mouse = path
            continue
        if "kbd" in handlers and ("keyboard" in lname or "translated" in lname):
            keyboard = path
    return keyboard, mouse, touchpad


def describe_devices(devices=None):
    rows = []
    for dev in devices if devices is not None else parse_input_devices():
        if not dev.get("event"):
            continue
        rows.append(
            {
                "event": dev["event"],
                "name": dev.get("name", ""),
                "handlers": dev.get("handlers", ""),
            }
        )
    return rows
