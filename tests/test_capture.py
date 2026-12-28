import unittest
from unittest.mock import patch

from connect_tablet.capture import (
    EV_KEY,
    EV_REL,
    EV_SYN,
    HIDKeyboardSender,
    HIDPointerSender,
    InputSwitcher,
    KEY_K,
    KEY_LEFTALT,
    KEY_LEFTCTRL,
    LINUX_TO_HID,
    REL_X,
    clamp_i8,
    keyboard_report,
)


class FakeReport:
    def __init__(self, notifying=True):
        self.notifying = notifying
        self.reports = []

    def set_hid_report(self, data):
        self.reports.append(bytes(data))


class FakeReader:
    def __init__(self, path="/dev/input/event3", events=None):
        self.path = path
        self.fd = 1
        self.grabbed = False
        self.closed = False
        self._events = list(events or [])

    def open(self):
        self.closed = False

    def close(self):
        self.grabbed = False
        self.closed = True

    def grab(self):
        self.grabbed = True

    def ungrab(self):
        self.grabbed = False

    def read_events(self):
        events, self._events = self._events, []
        return events


class CaptureTests(unittest.TestCase):
    def test_keyboard_report_pads_to_eight_bytes(self):
        report = keyboard_report(0x02, {0x04, 0x05})
        self.assertEqual(len(report), 8)
        self.assertEqual(report[0], 0x02)
        self.assertEqual(set(report[2:]), {0x04, 0x05, 0x00})

    def test_clamp_i8(self):
        self.assertEqual(clamp_i8(200), 127)
        self.assertEqual(clamp_i8(-200), -127)
        self.assertEqual(clamp_i8(12), 12)

    def test_laptop_mode_does_not_forward_keys(self):
        sender = HIDKeyboardSender(None, FakeReport())
        sender.handle_key(30, 1, forward=False)  # KEY_A
        self.assertEqual(sender.pressed, set())
        self.assertIn(30, sender.held)

    def test_tablet_mode_forwards_letter_a(self):
        report = FakeReport()
        sender = HIDKeyboardSender(None, report)
        sender.handle_key(30, 1, forward=True)
        self.assertIn(0x04, sender.pressed)
        self.assertTrue(report.reports)
        self.assertEqual(report.reports[-1][2], 0x04)

    def test_rapid_keypresses_are_queued_in_order_not_dropped(self):
        report = FakeReport()
        sender = HIDKeyboardSender(None, report)
        clock = [100]
        sender._now_ms = lambda: clock[0]

        sender.handle_key(30, 1, forward=True)  # a down
        clock[0] = 102
        sender.handle_key(30, 0, forward=True)  # a up
        clock[0] = 104
        sender.handle_key(48, 1, forward=True)  # b down

        self.assertEqual(len(report.reports), 1)
        self.assertEqual(report.reports[0][2], 0x04)

        clock[0] = 110
        sender.flush_pending()
        self.assertEqual(report.reports[1], bytes(8))  # a up preserved

        clock[0] = 118
        sender.flush_pending()
        self.assertEqual(report.reports[2][2], 0x05)  # b down preserved

    def test_release_all_bypasses_throttle_immediately(self):
        report = FakeReport()
        sender = HIDKeyboardSender(None, report)
        clock = [100]
        sender._now_ms = lambda: clock[0]

        sender.handle_key(30, 1, forward=True)  # a down at t=100
        clock[0] = 101
        sender.release_all()
        self.assertEqual(report.reports[-1], bytes(8))

    def test_key_repeat_does_not_spam_reports(self):
        report = FakeReport()
        sender = HIDKeyboardSender(None, report)
        sender.handle_key(30, 1, forward=True)
        sender.handle_key(30, 2, forward=True)
        sender.handle_key(30, 2, forward=True)
        self.assertEqual(len(report.reports), 1)

    def test_backslash_and_102nd_keymap_fixed(self):
        self.assertEqual(LINUX_TO_HID[43], 0x31)  # KEY_BACKSLASH
        self.assertEqual(LINUX_TO_HID[86], 0x64)  # KEY_102ND
        self.assertNotIn(54, LINUX_TO_HID)  # KEY_RIGHTSHIFT handled by MODIFIER_BITS

    def test_hotkey_codes_are_defined(self):
        self.assertEqual(KEY_LEFTCTRL, 29)
        self.assertEqual(KEY_LEFTALT, 56)
        self.assertEqual(KEY_K, 37)

    def test_switcher_refuses_tablet_mode_when_unsubscribed(self):
        kbd_char = FakeReport(notifying=False)
        switcher = InputSwitcher("/dev/input/event3", None, None, kbd_char, FakeReport())
        switcher.keyboard_reader = FakeReader()
        with patch.object(switcher, "_notify"):
            switcher.set_tablet_mode(True)
        self.assertFalse(switcher.tablet_mode)
        self.assertFalse(switcher.keyboard_reader.grabbed)

    def test_switcher_enters_and_exits_tablet_mode_via_hotkey(self):
        kbd_char = FakeReport(notifying=True)
        switcher = InputSwitcher("/dev/input/event3", None, None, kbd_char, FakeReport())
        reader = FakeReader(
            events=[
                (EV_KEY, KEY_LEFTCTRL, 1),
                (EV_KEY, KEY_LEFTALT, 1),
                (EV_KEY, KEY_K, 1),
                (EV_KEY, KEY_K, 0),
                (EV_KEY, KEY_LEFTALT, 0),
                (EV_KEY, KEY_LEFTCTRL, 0),
            ]
        )
        switcher.keyboard_reader = reader
        with patch.object(switcher, "_notify"):
            switcher.process_events()
            self.assertTrue(switcher.tablet_mode)
            self.assertTrue(reader.grabbed)

            # Toggle back to laptop mode even if an unrelated key is stuck in held
            switcher.keyboard.held.add(30)
            reader._events = [
                (EV_KEY, KEY_LEFTCTRL, 1),
                (EV_KEY, KEY_LEFTALT, 1),
                (EV_KEY, KEY_K, 1),
                (EV_KEY, KEY_K, 0),
                (EV_KEY, KEY_LEFTALT, 0),
                (EV_KEY, KEY_LEFTCTRL, 0),
            ]
            switcher.process_events()
            self.assertFalse(switcher.tablet_mode)
            self.assertFalse(reader.grabbed)

    def test_pointer_release_all_bypasses_throttle(self):
        mouse_char = FakeReport()
        sender = HIDPointerSender(None, None, mouse_char)
        clock = [100]
        sender._now_ms = lambda: clock[0]
        sender.handle_mouse_event(EV_REL, REL_X, 10, forward=True)
        sender.handle_mouse_event(EV_SYN, 0, 0, forward=True)
        clock[0] = 101
        sender.release_all()
        self.assertEqual(mouse_char.reports[-1], bytes(4))


if __name__ == "__main__":
    unittest.main()
