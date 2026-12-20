import io
import unittest

from connect_tablet.modes import apply_mode, normalize_mode, select_mode


class ModeTests(unittest.TestCase):
    def test_aliases(self):
        self.assertEqual(normalize_mode("1"), "keyboard")
        self.assertEqual(normalize_mode("trackpad"), "keyboard-trackpad")
        self.assertEqual(normalize_mode("MOUSE"), "keyboard-mouse")
        self.assertEqual(normalize_mode("all"), "all")
        self.assertIsNone(normalize_mode("nope"))

    def test_apply_mode_keyboard_only(self):
        self.assertEqual(apply_mode("keyboard", "/dev/input/event4", "/dev/input/event5"), (None, None))

    def test_apply_mode_trackpad(self):
        self.assertEqual(
            apply_mode("keyboard-trackpad", "/dev/input/event4", "/dev/input/event5"),
            (None, "/dev/input/event5"),
        )

    def test_apply_mode_mouse(self):
        self.assertEqual(
            apply_mode("keyboard-mouse", "/dev/input/event4", "/dev/input/event5"),
            ("/dev/input/event4", None),
        )

    def test_select_mode_non_tty_defaults_to_keyboard(self):
        stdin = io.StringIO()
        stdin.isatty = lambda: False
        self.assertEqual(select_mode("", stdin=stdin), "keyboard")

    def test_select_mode_rejects_unknown(self):
        with self.assertRaises(ValueError):
            select_mode("tablet")


if __name__ == "__main__":
    unittest.main()
