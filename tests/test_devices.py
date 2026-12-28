import unittest

from connect_tablet.devices import autodetect_devices, parse_input_devices


SAMPLE = [
    {
        "name": "AT Translated Set 2 keyboard",
        "handlers": "sysrq kbd leds event3",
        "event": "/dev/input/event3",
    },
    {
        "name": "ELAN2304:00 04F3:30FE Mouse",
        "handlers": "mouse0 event4",
        "event": "/dev/input/event4",
    },
    {
        "name": "ELAN2304:00 04F3:30FE Touchpad",
        "handlers": "mouse1 event5",
        "event": "/dev/input/event5",
    },
    {
        "name": "Power Button",
        "handlers": "kbd event2",
        "event": "/dev/input/event2",
    },
]


class DeviceTests(unittest.TestCase):
    def test_autodetect_prefers_real_keyboard_mouse_touchpad(self):
        keyboard, mouse, touchpad = autodetect_devices(SAMPLE)
        self.assertEqual(keyboard, "/dev/input/event3")
        self.assertEqual(mouse, "/dev/input/event4")
        self.assertEqual(touchpad, "/dev/input/event5")

    def test_autodetect_skips_avrcp_tablet_node(self):
        sample = SAMPLE + [
            {
                "name": "moto pad 60 neo (AVRCP)",
                "handlers": "kbd event13",
                "event": "/dev/input/event13",
            }
        ]
        keyboard, mouse, touchpad = autodetect_devices(sample)
        self.assertEqual(keyboard, "/dev/input/event3")

    def test_live_proc_parse_finds_event_nodes(self):
        devices = parse_input_devices()
        self.assertTrue(any(dev.get("event") for dev in devices))


if __name__ == "__main__":
    unittest.main()
