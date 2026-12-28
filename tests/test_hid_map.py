import unittest

from connect_tablet.hid import (
    BLE_UUID_CHR_HID_CONTROL_POINT,
    BLE_UUID_CHR_PNP_ID,
    BLE_UUID_CHR_PROTOCOL_MODE,
    BLE_UUID_DIS,
    BLE_UUID_HID,
    HID_INFO,
    REPORT_ID_KEYBOARD,
    REPORT_ID_MOUSE,
    REPORT_MAP,
    REPORT_TYPE_INPUT,
    REPORT_TYPE_OUTPUT,
    build_gatt_application,
)


class _DummyBus:
    """Minimal stub so dbus.service.Object can register in unit tests?"""


class ReportMapTests(unittest.TestCase):
    def test_composite_report_ids_present(self):
        self.assertIn(bytes([0x85, REPORT_ID_KEYBOARD]), REPORT_MAP)
        self.assertIn(bytes([0x85, REPORT_ID_MOUSE]), REPORT_MAP)

    def test_keyboard_and_mouse_usages_present(self):
        self.assertIn(bytes([0x09, 0x06]), REPORT_MAP)  # Keyboard
        self.assertIn(bytes([0x09, 0x02]), REPORT_MAP)  # Mouse

    def test_hid_info_marks_normally_connectable(self):
        self.assertEqual(len(HID_INFO), 4)
        flags = HID_INFO[3]
        self.assertTrue(flags & 0x02)  # NormallyConnectable

    def test_hogp_service_layout(self):
        import dbus
        from unittest.mock import patch

        with patch.object(dbus.service.Object, "__init__", lambda self, bus, path: None):
            events = []
            app, kbd, mouse, led = build_gatt_application(
                _DummyBus(),
                on_notify_change=lambda ch, en: events.append((ch.label, en)),
            )

        services_by_uuid = {s.uuid: s for s in app.services}
        self.assertIn(BLE_UUID_DIS, services_by_uuid)
        self.assertIn(BLE_UUID_HID, services_by_uuid)

        # PnP ID must be in Device Information Service per HOGP 1.0
        dis_uuids = {c.uuid for c in services_by_uuid[BLE_UUID_DIS].characteristics}
        hid_uuids = {c.uuid for c in services_by_uuid[BLE_UUID_HID].characteristics}
        self.assertIn(BLE_UUID_CHR_PNP_ID, dis_uuids)
        self.assertNotIn(BLE_UUID_CHR_PNP_ID, hid_uuids)

        # Protocol Mode and Control Point must support write-without-response
        hid_by_uuid = {c.uuid: c for c in services_by_uuid[BLE_UUID_HID].characteristics}
        self.assertIn(
            "write-without-response", hid_by_uuid[BLE_UUID_CHR_PROTOCOL_MODE].flags
        )
        self.assertIn(
            "write-without-response", hid_by_uuid[BLE_UUID_CHR_HID_CONTROL_POINT].flags
        )

        # Control Point accepts both Suspend (0) and Exit Suspend (1)
        ctrl = hid_by_uuid[BLE_UUID_CHR_HID_CONTROL_POINT]
        ctrl.WriteValueInternal(b"\x00", {})
        self.assertTrue(ctrl.suspended)
        ctrl.WriteValueInternal(b"\x01", {})
        self.assertFalse(ctrl.suspended)

        # Report Reference descriptors match Input/Output report types
        self.assertEqual([int(b) for b in kbd.report_ref.value], [REPORT_ID_KEYBOARD, REPORT_TYPE_INPUT])
        self.assertEqual([int(b) for b in led.report_ref.value], [REPORT_ID_KEYBOARD, REPORT_TYPE_OUTPUT])
        self.assertEqual([int(b) for b in mouse.report_ref.value], [REPORT_ID_MOUSE, REPORT_TYPE_INPUT])

        # Subscribe callback fires and dropped reports are tracked before subscription
        emitted = []
        kbd.PropertiesChanged = lambda iface, changed, inv: emitted.append(changed)
        self.assertFalse(kbd.set_hid_report(bytes([0, 0, 0x04, 0, 0, 0, 0, 0])))
        self.assertEqual(kbd.dropped_count, 1)
        kbd.StartNotify()
        self.assertEqual(events, [("keyboard input", True)])
        self.assertTrue(kbd.set_hid_report(bytes([0, 0, 0x04, 0, 0, 0, 0, 0])))
        self.assertEqual(kbd.notify_count, 1)
        self.assertEqual(len(emitted), 1)
        kbd.StopNotify()
        self.assertEqual(events[-1], ("keyboard input", False))


if __name__ == "__main__":
    unittest.main()
