import unittest

from connect_tablet.hid import REPORT_ID_KEYBOARD, REPORT_ID_MOUSE, REPORT_MAP


class ReportMapTests(unittest.TestCase):
    def test_composite_report_ids_present(self):
        self.assertIn(bytes([0x85, REPORT_ID_KEYBOARD]), REPORT_MAP)
        self.assertIn(bytes([0x85, REPORT_ID_MOUSE]), REPORT_MAP)

    def test_keyboard_and_mouse_usages_present(self):
        self.assertIn(bytes([0x09, 0x06]), REPORT_MAP)  # Keyboard
        self.assertIn(bytes([0x09, 0x02]), REPORT_MAP)  # Mouse


if __name__ == "__main__":
    unittest.main()
