"""Exclusive laptop/tablet input capture.

Laptop mode: selected devices stay on this machine; the adapter only
watches for the toggle hotkey.

Tablet mode: selected devices are grabbed so this desktop does not see
them, and events are forwarded over BLE HID.

Toggle: Ctrl+Alt+K (also Scroll Lock, if the keyboard has it).
The switch happens after the hotkey keys are released, so modifiers do
not stick on either side.
"""

from collections import deque
import errno
import fcntl
import os
import struct
import time

EVIOCGRAB = 0x40044590
EV_FMT = "llHHi"
EV_SIZE = struct.calcsize(EV_FMT)

EV_SYN = 0x00
EV_KEY = 0x01
EV_REL = 0x02
EV_ABS = 0x03

REL_X = 0x00
REL_Y = 0x01
REL_WHEEL = 0x08

ABS_X = 0x00
ABS_Y = 0x01
ABS_MT_SLOT = 0x2F
ABS_MT_POSITION_X = 0x35
ABS_MT_POSITION_Y = 0x36
ABS_MT_TRACKING_ID = 0x39

BTN_LEFT = 0x110
BTN_RIGHT = 0x111
BTN_MIDDLE = 0x112
BTN_TOUCH = 0x14A

KEY_LEFTCTRL = 29
KEY_RIGHTCTRL = 97
KEY_LEFTALT = 56
KEY_RIGHTALT = 100
KEY_K = 37
KEY_SCROLLLOCK = 70

CTRL_KEYS = {KEY_LEFTCTRL, KEY_RIGHTCTRL}
ALT_KEYS = {KEY_LEFTALT, KEY_RIGHTALT}

LINUX_TO_HID = {
    1: 0x29, 2: 0x1E, 3: 0x1F, 4: 0x20, 5: 0x21, 6: 0x22, 7: 0x23, 8: 0x24,
    9: 0x25, 10: 0x26, 11: 0x27, 12: 0x2D, 13: 0x2E, 14: 0x2A, 15: 0x2B,
    16: 0x14, 17: 0x1A, 18: 0x08, 19: 0x15, 20: 0x17, 21: 0x1C, 22: 0x18,
    23: 0x0C, 24: 0x12, 25: 0x13, 26: 0x2F, 27: 0x30, 28: 0x28,
    30: 0x04, 31: 0x16, 32: 0x07, 33: 0x09, 34: 0x0A, 35: 0x0B, 36: 0x0D,
    37: 0x0E, 38: 0x0F, 39: 0x33, 40: 0x34, 41: 0x35,
    43: 0x31, 44: 0x1D, 45: 0x1B, 46: 0x06, 47: 0x19, 48: 0x05, 49: 0x11,
    50: 0x10, 51: 0x36, 52: 0x37, 53: 0x38,
    57: 0x2C, 58: 0x39, 59: 0x3A, 60: 0x3B, 61: 0x3C, 62: 0x3D, 63: 0x3E,
    64: 0x3F, 65: 0x40, 66: 0x41, 67: 0x42, 68: 0x43, 70: 0x47,
    86: 0x64, 87: 0x44, 88: 0x45, 99: 0x46, 119: 0x48, 127: 0x65,
    110: 0x49, 102: 0x4A, 104: 0x4B, 111: 0x4C, 107: 0x4D, 109: 0x4E,
    106: 0x4F, 105: 0x50, 108: 0x51, 103: 0x52,
    69: 0x53, 98: 0x54, 55: 0x55, 74: 0x56, 78: 0x57, 96: 0x58,
    79: 0x59, 80: 0x5A, 81: 0x5B, 75: 0x5C, 76: 0x5D, 77: 0x5E,
    71: 0x5F, 72: 0x60, 73: 0x61, 82: 0x62, 83: 0x63,
}

MODIFIER_BITS = {
    29: 0,
    42: 1,
    56: 2,
    125: 3,
    97: 4,
    54: 5,
    100: 6,
    126: 7,
}


def clamp_i8(value):
    if value > 127:
        return 127
    if value < -127:
        return -127
    return int(value)


def keyboard_report(modifiers, pressed):
    keycodes = sorted(pressed)[:6]
    while len(keycodes) < 6:
        keycodes.append(0)
    return bytes([modifiers, 0x00]) + bytes(keycodes)


class EvdevReader:
    def __init__(self, path, log=print):
        self.path = path
        self.log = log
        self.fd = None
        self._buf = b""
        self.grabbed = False
        self.closed = False

    def open(self):
        self.fd = os.open(self.path, os.O_RDWR | os.O_NONBLOCK)
        self.closed = False

    def close(self):
        self.ungrab()
        if self.fd is not None:
            os.close(self.fd)
            self.fd = None
        self.closed = True

    def grab(self):
        if self.fd is None or self.grabbed:
            return
        fcntl.ioctl(self.fd, EVIOCGRAB, 1)
        self.grabbed = True

    def ungrab(self):
        if self.fd is None or not self.grabbed:
            return
        try:
            fcntl.ioctl(self.fd, EVIOCGRAB, 0)
        except OSError as exc:
            self.log(f"ungrab {self.path} failed: {exc}")
        self.grabbed = False

    def read_events(self):
        events = []
        if self.fd is None:
            self.closed = True
            return events
        while True:
            try:
                data = os.read(self.fd, 4096)
            except BlockingIOError:
                break
            except OSError as exc:
                if exc.errno == errno.EAGAIN:
                    break
                self.log(f"input read error on {self.path}: {exc}")
                self.close()
                break
            if not data:
                break
            self._buf += data
            while len(self._buf) >= EV_SIZE:
                chunk, self._buf = self._buf[:EV_SIZE], self._buf[EV_SIZE:]
                _sec, _usec, etype, code, value = struct.unpack(EV_FMT, chunk)
                events.append((etype, code, value))
        return events


class HIDKeyboardSender:
    # Fast BLE connection intervals are typically 7.5-15ms. A FIFO queue with a
    # 7ms spacing avoids overflowing BlueZ while never dropping quick taps or
    # modifier transitions.
    NOTIFY_MIN_INTERVAL_MS = 7
    MAX_QUEUE_SIZE = 128

    def __init__(self, reader, report_char, log=print, debug=False):
        self.reader = reader
        self.report_char = report_char
        self.log = log
        self.debug = debug
        self.pressed = set()
        self.modifiers = 0x00
        self.held = set()
        self._last_send_ms = 0
        self._queue = deque()
        self._last_report = None

    def reset_state(self):
        self.pressed.clear()
        self.modifiers = 0x00
        self._last_report = None
        self._queue.clear()

    def release_all(self):
        """Clear all keys/modifiers and emit an all-zero release report immediately."""
        self.reset_state()
        self._send_report(force=True, immediate=True)

    def _now_ms(self):
        return time.monotonic_ns() // 1_000_000

    def _emit_now(self, report):
        self._last_send_ms = self._now_ms()
        if self.debug:
            self.log(f"  [HID kbd] {report.hex()}")
        try:
            self.report_char.set_hid_report(report)
        except Exception as exc:
            self.log(f"keyboard send failed: {exc}")

    def handle_key(self, code, value, forward):
        if value == 1:
            self.held.add(code)
        elif value == 0:
            self.held.discard(code)

        if not forward:
            return

        # In USB/BLE HID, the host generates key repeat from held keycodes.
        if value == 2:
            return

        if code in MODIFIER_BITS:
            bit = MODIFIER_BITS[code]
            if value == 1:
                self.modifiers |= (1 << bit)
            elif value == 0:
                self.modifiers &= ~(1 << bit)
        else:
            hid = LINUX_TO_HID.get(code)
            if hid is None:
                return
            if value == 1:
                self.pressed.add(hid)
            elif value == 0:
                self.pressed.discard(hid)
        self._send_report()

    def _send_report(self, force=False, immediate=False):
        if self.report_char is None:
            return
        report = keyboard_report(self.modifiers, self.pressed)
        if not force and report == self._last_report:
            return
        self._last_report = report
        if immediate:
            self._queue.clear()
            self._emit_now(report)
            return
        now = self._now_ms()
        if not self._queue and now - self._last_send_ms >= self.NOTIFY_MIN_INTERVAL_MS:
            self._emit_now(report)
        else:
            if len(self._queue) >= self.MAX_QUEUE_SIZE:
                self._queue.popleft()
            self._queue.append(report)

    def flush_pending(self):
        if not self._queue or self.report_char is None:
            return
        now = self._now_ms()
        if now - self._last_send_ms >= self.NOTIFY_MIN_INTERVAL_MS:
            self._emit_now(self._queue.popleft())


class HIDPointerSender:
    NOTIFY_MIN_INTERVAL_MS = 10

    def __init__(self, mouse_reader, touchpad_reader, report_char, log=print, debug=False,
                 touchpad_scale=3):
        self.mouse_reader = mouse_reader
        self.touchpad_reader = touchpad_reader
        self.report_char = report_char
        self.log = log
        self.debug = debug
        self.touchpad_scale = max(1, int(touchpad_scale))
        self.buttons = 0
        self._last_send_ms = 0
        self._pending = None
        self._tp_x = None
        self._tp_y = None
        self._tp_last_x = None
        self._tp_last_y = None
        self._tp_slot = 0
        self._tp_active_slots = set()
        self._tp_touching = False
        self._tp_btn_left = False
        self._accum_x = 0
        self._accum_y = 0
        self._accum_wheel = 0
        self._last_buttons = None

    def reset_state(self):
        self.buttons = 0
        self._pending = None
        self._tp_x = self._tp_y = None
        self._tp_last_x = self._tp_last_y = None
        self._tp_active_slots.clear()
        self._tp_touching = False
        self._tp_btn_left = False
        self._accum_x = self._accum_y = self._accum_wheel = 0

    def release_all(self):
        self.reset_state()
        self._emit(force=True, immediate=True)

    def _now_ms(self):
        return time.monotonic_ns() // 1_000_000

    def handle_mouse_event(self, etype, code, value, forward):
        if not forward:
            return
        if etype == EV_REL:
            if code == REL_X:
                self._accum_x += value
            elif code == REL_Y:
                self._accum_y += value
            elif code == REL_WHEEL:
                self._accum_wheel += value
        elif etype == EV_KEY:
            bit = {BTN_LEFT: 0, BTN_RIGHT: 1, BTN_MIDDLE: 2}.get(code)
            if bit is None:
                return
            if value:
                self.buttons |= (1 << bit)
            else:
                self.buttons &= ~(1 << bit)
            self._emit()
        elif etype == EV_SYN:
            self._emit()

    def handle_touchpad_event(self, etype, code, value, forward):
        if etype == EV_ABS:
            if code == ABS_MT_SLOT:
                self._tp_slot = value
            elif code in (ABS_X, ABS_MT_POSITION_X):
                self._tp_x = value
            elif code in (ABS_Y, ABS_MT_POSITION_Y):
                self._tp_y = value
            elif code == ABS_MT_TRACKING_ID:
                if value < 0:
                    self._tp_active_slots.discard(self._tp_slot)
                else:
                    self._tp_active_slots.add(self._tp_slot)
            return
        if etype == EV_KEY:
            if code == BTN_TOUCH:
                self._tp_touching = bool(value)
                if not self._tp_touching:
                    self._tp_last_x = self._tp_last_y = None
            elif code == BTN_LEFT:
                self._tp_btn_left = bool(value)
                if forward:
                    if value:
                        self.buttons |= 0x01
                    else:
                        self.buttons &= ~0x01
                    self._emit()
            elif code == BTN_RIGHT and forward:
                if value:
                    self.buttons |= 0x02
                else:
                    self.buttons &= ~0x02
                self._emit()
            elif code == BTN_MIDDLE and forward:
                if value:
                    self.buttons |= 0x04
                else:
                    self.buttons &= ~0x04
                self._emit()
            return
        if etype != EV_SYN or not forward:
            return

        touching = self._tp_touching or bool(self._tp_active_slots) or self._tp_btn_left
        two_finger = len(self._tp_active_slots) >= 2
        if touching and self._tp_x is not None and self._tp_y is not None:
            if self._tp_last_x is not None and self._tp_last_y is not None:
                dx = self._tp_x - self._tp_last_x
                dy = self._tp_y - self._tp_last_y
                if two_finger:
                    self._accum_wheel += int(-dy / self.touchpad_scale)
                else:
                    self._accum_x += int(dx / self.touchpad_scale)
                    self._accum_y += int(dy / self.touchpad_scale)
            self._tp_last_x = self._tp_x
            self._tp_last_y = self._tp_y
        else:
            self._tp_last_x = self._tp_last_y = None
        self._emit()

    def _emit(self, force=False, immediate=False):
        if self.report_char is None:
            return
        dx = clamp_i8(self._accum_x)
        dy = clamp_i8(self._accum_y)
        wheel = clamp_i8(self._accum_wheel)
        self._accum_x -= dx
        self._accum_y -= dy
        self._accum_wheel -= wheel
        if not force and dx == 0 and dy == 0 and wheel == 0 and self._pending is None:
            if self._last_buttons == self.buttons:
                return
        report = struct.pack("Bbbb", self.buttons & 0x07, dx, dy, wheel)
        self._last_buttons = self.buttons
        if self.debug:
            self.log(f"  [HID mouse] {report.hex()}")
        now = self._now_ms()
        if immediate or now - self._last_send_ms >= self.NOTIFY_MIN_INTERVAL_MS:
            self._last_send_ms = now
            self._pending = None
            try:
                self.report_char.set_hid_report(report)
            except Exception as exc:
                self.log(f"mouse send failed: {exc}")
            if not immediate and (self._accum_x or self._accum_y or self._accum_wheel):
                self._pending = True
        else:
            self._pending = True

    def flush_pending(self):
        if not self._pending or self.report_char is None:
            return
        now = self._now_ms()
        if now - self._last_send_ms >= self.NOTIFY_MIN_INTERVAL_MS:
            self._pending = None
            self._emit(force=True)


class InputSwitcher:
    """Owns devices and switches exclusive capture between laptop and tablet."""

    def __init__(self, keyboard_path, mouse_path, touchpad_path,
                 keyboard_char, mouse_char, log=print, debug=False,
                 start_tablet=False, mode="keyboard", require_subscription=True):
        self.log = log
        self.debug = debug
        self.mode = mode
        self.tablet_mode = False
        self.require_subscription = bool(require_subscription)
        self._pending_tablet = None
        self._hotkey_latched = False
        self._hotkey_release_keys = set()
        self.keyboard_char = keyboard_char
        self.mouse_char = mouse_char
        self.keyboard_reader = EvdevReader(keyboard_path, log=log)
        self.mouse_reader = EvdevReader(mouse_path, log=log) if mouse_path else None
        self.touchpad_reader = EvdevReader(touchpad_path, log=log) if touchpad_path else None
        self.keyboard = HIDKeyboardSender(self.keyboard_reader, keyboard_char, log=log, debug=debug)
        self.pointer = HIDPointerSender(
            self.mouse_reader, self.touchpad_reader, mouse_char, log=log, debug=debug
        )
        self._start_tablet = start_tablet

    def _is_keyboard_subscribed(self):
        return bool(getattr(self.keyboard_char, "notifying", True))

    def _pointer_label(self):
        parts = []
        if self.mouse_reader:
            parts.append("mouse")
        if self.touchpad_reader:
            parts.append("trackpad")
        return " and ".join(parts) if parts else None

    def open(self):
        self.keyboard_reader.open()
        if self.mouse_reader:
            try:
                self.mouse_reader.open()
            except OSError as exc:
                self.log(f"WARN: cannot open mouse {self.mouse_reader.path}: {exc}")
                self.mouse_reader = None
        if self.touchpad_reader:
            try:
                self.touchpad_reader.open()
            except OSError as exc:
                self.log(f"WARN: cannot open touchpad {self.touchpad_reader.path}: {exc}")
                self.touchpad_reader = None
        if self._start_tablet:
            self.set_tablet_mode(True)

    def close(self):
        try:
            self.set_tablet_mode(False, notify=False)
        except Exception:
            self._force_ungrab()
        self.keyboard_reader.close()
        if self.mouse_reader:
            self.mouse_reader.close()
        if self.touchpad_reader:
            self.touchpad_reader.close()

    def _force_ungrab(self):
        self.keyboard_reader.ungrab()
        if self.mouse_reader:
            self.mouse_reader.ungrab()
        if self.touchpad_reader:
            self.touchpad_reader.ungrab()
        self.tablet_mode = False

    def on_disconnect(self):
        self.keyboard.reset_state()
        self.pointer.reset_state()
        if self.tablet_mode:
            self.log("Tablet disconnected — returning input to the laptop")
            self.set_tablet_mode(False)

    def _notify(self, title, body):
        self.log(f"{title}: {body}")
        try:
            os.spawnlp(
                os.P_NOWAIT,
                "notify-send",
                "notify-send",
                "-a",
                "connect-tablet",
                title,
                body,
            )
        except Exception:
            pass

    def set_tablet_mode(self, enabled, notify=True):
        enabled = bool(enabled)
        if enabled == self.tablet_mode and (
            (enabled and self.keyboard_reader.grabbed)
            or (not enabled and not self.keyboard_reader.grabbed)
        ):
            self._pending_tablet = None
            self._hotkey_latched = False
            return
        if enabled:
            if self.require_subscription and not self._is_keyboard_subscribed():
                self.log(
                    "Tablet HID is not subscribed yet — staying in laptop mode "
                    "so you don't lose keyboard input."
                )
                self.log(
                    "  Wait for 'BLE HID keyboard input notifications SUBSCRIBED'. "
                    "If the tablet only connects over BR/EDR audio/AVRCP, forget "
                    "it on the tablet and pair again."
                )
                if notify:
                    self._notify(
                        "Tablet HID not ready",
                        "Stay in laptop mode until the tablet subscribes over BLE HID.",
                    )
                self._pending_tablet = None
                self._hotkey_latched = False
                self._hotkey_release_keys.clear()
                return
            try:
                self.keyboard.release_all()
                self.pointer.release_all()
                self.keyboard_reader.grab()
                if self.mouse_reader:
                    self.mouse_reader.grab()
                if self.touchpad_reader:
                    self.touchpad_reader.grab()
            except OSError as exc:
                self._force_ungrab()
                self.log(f"Could not grab devices for tablet mode: {exc}")
                self._notify(
                    "Tablet input failed",
                    "Keyboard stayed on the laptop. Check input-device permissions.",
                )
                self._pending_tablet = None
                self._hotkey_latched = False
                self._hotkey_release_keys.clear()
                return
            self.tablet_mode = True
            if notify:
                pointer = self._pointer_label()
                what = f"Keyboard and {pointer}" if pointer else "Keyboard"
                verb = "control" if pointer else "controls"
                self._notify(
                    "Tablet input ON",
                    f"{what} now {verb} the tablet. Ctrl+Alt+K returns them to the laptop.",
                )
        else:
            self.keyboard.release_all()
            self.pointer.release_all()
            self._force_ungrab()
            if notify:
                pointer = self._pointer_label()
                what = f"Keyboard and {pointer}" if pointer else "Keyboard"
                verb = "control" if pointer else "controls"
                self._notify(
                    "Laptop input ON",
                    f"{what} {verb} this laptop. Ctrl+Alt+K sends them to the tablet.",
                )
        self._pending_tablet = None
        self._hotkey_latched = False
        self._hotkey_release_keys.clear()

    def _ctrl_held(self):
        return bool(self.keyboard.held & CTRL_KEYS)

    def _alt_held(self):
        return bool(self.keyboard.held & ALT_KEYS)

    def _maybe_latch_hotkey(self, code, value):
        if value != 1:
            return False
        if code == KEY_SCROLLLOCK:
            self._hotkey_latched = True
            self._hotkey_release_keys = {KEY_SCROLLLOCK}
            self._pending_tablet = not self.tablet_mode
            if self.tablet_mode:
                self.keyboard.release_all()
            return True
        if code == KEY_K and self._ctrl_held() and self._alt_held():
            self._hotkey_latched = True
            self._hotkey_release_keys = (
                (self.keyboard.held & (CTRL_KEYS | ALT_KEYS)) | {KEY_K}
            )
            self._pending_tablet = not self.tablet_mode
            if self.tablet_mode:
                self.keyboard.release_all()
            return True
        return False

    def _maybe_commit_hotkey(self):
        if self._pending_tablet is None:
            return
        if self.keyboard.held & self._hotkey_release_keys:
            return
        self.set_tablet_mode(self._pending_tablet)

    def process_events(self):
        if self.keyboard_reader.closed or self.keyboard_reader.fd is None:
            raise RuntimeError(f"keyboard device closed: {self.keyboard_reader.path}")

        forward = self.tablet_mode and self._pending_tablet is None

        for etype, code, value in self.keyboard_reader.read_events():
            if etype != EV_KEY:
                continue
            swallowed = self._maybe_latch_hotkey(code, value)
            if swallowed:
                if value == 1:
                    self.keyboard.held.add(code)
                elif value == 0:
                    self.keyboard.held.discard(code)
                continue
            self.keyboard.handle_key(code, value, forward=forward and not self._hotkey_latched)

        if self.mouse_reader:
            for etype, code, value in self.mouse_reader.read_events():
                self.pointer.handle_mouse_event(etype, code, value, forward=forward)

        if self.touchpad_reader:
            for etype, code, value in self.touchpad_reader.read_events():
                self.pointer.handle_touchpad_event(etype, code, value, forward=forward)

        self._maybe_commit_hotkey()
        self.keyboard.flush_pending()
        self.pointer.flush_pending()
