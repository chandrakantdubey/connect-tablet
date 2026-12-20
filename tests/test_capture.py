import unittest

from connect_tablet.capture import (
    HIDKeyboardSender,
    KEY_K,
    KEY_LEFTALT,
    KEY_LEFTCTRL,
    clamp_i8,
    keyboard_report,
)


class FakeReport:
    def __init__(self):
        self.reports = []

    def set_hid_report(self, data):
        self.reports.append(bytes(data))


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

    def test_hotkey_codes_are_defined(self):
        self.assertEqual(KEY_LEFTCTRL, 29)
        self.assertEqual(KEY_LEFTALT, 56)
        self.assertEqual(KEY_K, 37)


if __name__ == "__main__":
    unittest.main()
