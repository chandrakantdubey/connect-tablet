"""BLE HID-over-GATT peripheral for keyboard and mouse reports.

The GATT/BlueZ layer is derived from bt-keyboard-adapter (MIT, GwynTel).
Laptop/tablet switching, device modes, and runtime hardening are part of
connect-tablet.
"""

import glob
import os
import signal

import dbus
import dbus.exceptions
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

from .capture import InputSwitcher
from .lock import InstanceLock
from .log import log, section

# MUST be called at module level — @dbus.service.method decorators are evaluated
# at class-definition time, BEFORE main() runs. Without this, the Agent1 methods
# silently fail to register and pairing breaks.
dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)

# ---------------------------------------------------------------------------
# Bluetooth / GATT constants
# ---------------------------------------------------------------------------
BLE_UUID_HID = "00001812-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_REPORT_MAP = "00002a4b-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_INFO = "00002a4a-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_CONTROL_POINT = "00002a4c-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_REPORT = "00002a4d-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_PROTOCOL_MODE = "00002a4e-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_PNP_ID = "00002a50-0000-1000-8000-00805f9b34fb"
BLE_UUID_DIS = "0000180a-0000-1000-8000-00805f9b34fb"
BLE_UUID_MANUFACTURER_NAME = "00002a29-0000-1000-8000-00805f9b34fb"
BLE_UUID_MODEL_NUMBER = "00002a24-0000-1000-8000-00805f9b34fb"
BLE_UUID_BATTERY = "0000180f-0000-1000-8000-00805f9b34fb"
BLE_UUID_BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"

BLE_UUID_DESC_REPORT_REFERENCE = "00002908-0000-1000-8000-00805f9b34fb"

SERVICE_APP_PATH = "/com/connecttablet/hid"
SERVICE_PATH = "/com/connecttablet/hid/service"
ADV_PATH = "/com/connecttablet/hid/advertisement"
AGENT_PATH = "/com/connecttablet/hid/agent"

# Report Reference descriptor report types (HOGP 1.0 Section 3.3.3.1)
REPORT_TYPE_INPUT = 1
REPORT_TYPE_OUTPUT = 2
REPORT_TYPE_FEATURE = 3

# Composite HID-over-GATT report map: keyboard (Report ID 1) + mouse (Report ID 2).
# Android binds only the first HID service, so both collections live in one map.
# HOGP carries the Report ID in the Report Reference descriptor, not in the
# notification payload.
REPORT_ID_KEYBOARD = 1
REPORT_ID_MOUSE = 2
REPORT_MAP = bytes(
    [
        # --- Keyboard ---
        0x05, 0x01,  # Usage Page (Generic Desktop)
        0x09, 0x06,  # Usage (Keyboard)
        0xA1, 0x01,  # Collection (Application)
        0x85, REPORT_ID_KEYBOARD,  # Report ID (1)
        # Modifier byte (8 modifier keys as bits)
        0x05, 0x07,  #   Usage Page (Key Codes)
        0x19, 0xE0,  #   Usage Minimum (224)
        0x29, 0xE7,  #   Usage Maximum (231)
        0x15, 0x00,  #   Logical Minimum (0)
        0x25, 0x01,  #   Logical Maximum (1)
        0x75, 0x01,  #   Report Size (1)
        0x95, 0x08,  #   Report Count (8)
        0x81, 0x02,  #   Input (Data, Variable, Absolute) -- modifier byte
        # Reserved byte
        0x95, 0x01,  #   Report Count (1)
        0x75, 0x08,  #   Report Size (8)
        0x81, 0x03,  #   Input (Constant) -- reserved
        # LED output report (5 LEDs + 3 padding bits)
        0x95, 0x05,  #   Report Count (5)
        0x75, 0x01,  #   Report Size (1)
        0x05, 0x08,  #   Usage Page (LEDs)
        0x19, 0x01,  #   Usage Minimum (1)
        0x29, 0x05,  #   Usage Maximum (5)
        0x91, 0x02,  #   Output (Data, Variable, Absolute)
        0x95, 0x01,  #   Report Count (1)
        0x75, 0x03,  #   Report Size (3)
        0x91, 0x03,  #   Output (Constant)
        # 6-byte keycodes
        0x95, 0x06,  #   Report Count (6)
        0x75, 0x08,  #   Report Size (8)
        0x15, 0x00,  #   Logical Minimum (0)
        0x25, 0x65,  #   Logical Maximum (101)
        0x05, 0x07,  #   Usage Page (Key Codes)
        0x19, 0x00,  #   Usage Minimum (0)
        0x29, 0x65,  #   Usage Maximum (101)
        0x81, 0x00,  #   Input (Data, Array) -- 6 keycodes
        0xC0,  # End Collection
        # --- Mouse ---
        0x05, 0x01,  # Usage Page (Generic Desktop)
        0x09, 0x02,  # Usage (Mouse)
        0xA1, 0x01,  # Collection (Application)
        0x85, REPORT_ID_MOUSE,  # Report ID (2)
        0x09, 0x01,  #   Usage (Pointer)
        0xA1, 0x00,  #   Collection (Physical)
        0x05, 0x09,  #     Usage Page (Buttons)
        0x19, 0x01,  #     Usage Minimum (1)
        0x29, 0x03,  #     Usage Maximum (3)
        0x15, 0x00,  #     Logical Minimum (0)
        0x25, 0x01,  #     Logical Maximum (1)
        0x95, 0x03,  #     Report Count (3)
        0x75, 0x01,  #     Report Size (1)
        0x81, 0x02,  #     Input (Data, Variable, Absolute)
        0x95, 0x01,  #     Report Count (1)
        0x75, 0x05,  #     Report Size (5)
        0x81, 0x03,  #     Input (Constant) -- padding
        0x05, 0x01,  #     Usage Page (Generic Desktop)
        0x09, 0x30,  #     Usage (X)
        0x09, 0x31,  #     Usage (Y)
        0x09, 0x38,  #     Usage (Wheel)
        0x15, 0x81,  #     Logical Minimum (-127)
        0x25, 0x7F,  #     Logical Maximum (127)
        0x75, 0x08,  #     Report Size (8)
        0x95, 0x03,  #     Report Count (3)
        0x81, 0x06,  #     Input (Data, Variable, Relative)
        0xC0,  #   End Collection
        0xC0,  # End Collection
    ]
)

# HID Information value: bcdHID=1.11, country=0, flags: RemoteWake (0x01) | NormallyConnectable (0x02)
HID_INFO = bytes([0x11, 0x01, 0x00, 0x03])

# PnP information: Vendor ID Source=Bluetooth SIG (0x01), generic IDs
PNP_ID = bytes([0x01, 0x05, 0xAC, 0x01, 0x34, 0x12, 0x00, 0x01])

# Appearance for HID keyboard = 961 (0x03C1)
APPEARANCE_KEYBOARD = 0x03C1


# ---------------------------------------------------------------------------
# D-Bus exception helpers
# ---------------------------------------------------------------------------
class InvalidArgsException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.freedesktop.DBus.Error.InvalidArgs"


class NotSupportedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotSupported"


def _to_dbus_bytes(data):
    return dbus.Array([dbus.Byte(b) for b in data], signature="y")


# ---------------------------------------------------------------------------
# Low-level D-Bus GATT objects
# ---------------------------------------------------------------------------
class Application(dbus.service.Object):
    def __init__(self, bus):
        self.path = SERVICE_APP_PATH
        self.services = []
        dbus.service.Object.__init__(self, bus, self.path)

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_service(self, service):
        self.services.append(service)

    @dbus.service.method(
        "org.freedesktop.DBus.ObjectManager", in_signature="", out_signature="a{oa{sa{sv}}}"
    )
    def GetManagedObjects(self):
        response = {}
        for service in self.services:
            response[service.get_path()] = service.get_properties()
            for ch in service.get_characteristics():
                response[ch.get_path()] = ch.get_properties()
                for desc in ch.get_descriptors():
                    response[desc.get_path()] = desc.get_properties()
        return response


class Service(dbus.service.Object):
    PATH_BASE = SERVICE_PATH

    def __init__(self, bus, index, uuid, primary):
        self.path = self.PATH_BASE + "/service" + str(index)
        self.bus = bus
        self.uuid = uuid
        self.primary = primary
        self.characteristics = []
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {
            "org.bluez.GattService1": {
                "UUID": self.uuid,
                "Primary": dbus.Boolean(self.primary),
                "Characteristics": dbus.Array(
                    [dbus.ObjectPath(c.get_path()) for c in self.characteristics],
                    signature="o",
                ),
            }
        }

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_characteristic(self, characteristic):
        self.characteristics.append(characteristic)

    def get_characteristics(self):
        return self.characteristics


class Characteristic(dbus.service.Object):
    def __init__(self, bus, index, uuid, flags, service):
        self.path = service.path + "/char" + str(index)
        self.bus = bus
        self.uuid = uuid
        self.service = service
        self.flags = flags
        self.descriptors = []
        self.notifying = False
        self._value = dbus.Array([], signature="y")
        self._on_notify_change = None
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {
            "org.bluez.GattCharacteristic1": {
                "UUID": self.uuid,
                "Service": self.service.get_path(),
                "Flags": self.flags,
                "Notifying": dbus.Boolean(self.notifying),
                "Descriptors": dbus.Array(
                    [dbus.ObjectPath(d.get_path()) for d in self.descriptors],
                    signature="o",
                ),
            }
        }

    def get_path(self):
        return dbus.ObjectPath(self.path)

    def add_descriptor(self, descriptor):
        self.descriptors.append(descriptor)

    def get_descriptors(self):
        return self.descriptors

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="aya{sv}", out_signature=""
    )
    def WriteValue(self, value, options):
        self.WriteValueInternal(dbus.ByteArray(value), options)

    def WriteValueInternal(self, value, options):
        raise NotSupportedException()

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="a{sv}", out_signature="ay"
    )
    def ReadValue(self, options):
        return self.ReadValueInternal(options)

    def ReadValueInternal(self, options):
        raise NotSupportedException()

    def _set_notifying(self, enabled):
        changed = self.notifying != bool(enabled)
        self.notifying = bool(enabled)
        if changed and self._on_notify_change is not None:
            self._on_notify_change(self, self.notifying)

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="", out_signature=""
    )
    def StartNotify(self):
        self._set_notifying(True)

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="", out_signature=""
    )
    def StopNotify(self):
        self._set_notifying(False)

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    def notify_update(self, data):
        """Emit PropertiesChanged so BlueZ forwards a notification to the peer."""
        value = _to_dbus_bytes(data)
        self._value = value
        if not self.notifying:
            return False
        self.PropertiesChanged(
            "org.bluez.GattCharacteristic1",
            {"Value": value},
            [],
        )
        return True


class Descriptor(dbus.service.Object):
    def __init__(self, bus, index, uuid, flags, characteristic):
        self.path = characteristic.path + "/desc" + str(index)
        self.bus = bus
        self.uuid = uuid
        self.characteristic = characteristic
        self.flags = flags
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {
            "org.bluez.GattDescriptor1": {
                "UUID": self.uuid,
                "Characteristic": self.characteristic.get_path(),
                "Flags": self.flags,
            }
        }

    def get_path(self):
        return dbus.ObjectPath(self.path)

    @dbus.service.method(
        "org.bluez.GattDescriptor1", in_signature="aya{sv}", out_signature=""
    )
    def WriteValue(self, value, options):
        raise NotSupportedException()

    @dbus.service.method(
        "org.bluez.GattDescriptor1", in_signature="a{sv}", out_signature="ay"
    )
    def ReadValue(self, options):
        return _to_dbus_bytes(self.ReadValueInternal(options))

    def ReadValueInternal(self, options):
        raise NotSupportedException()


# ---------------------------------------------------------------------------
# Concrete HID characteristics (HOGP 1.0)
# ---------------------------------------------------------------------------
class ProtocolModeCharacteristic(Characteristic):
    def __init__(self, bus, index, service, debug=False):
        super().__init__(
            bus,
            index,
            BLE_UUID_CHR_PROTOCOL_MODE,
            ["read", "write-without-response", "encrypt-read", "encrypt-write"],
            service,
        )
        self.debug = debug
        self.value = [dbus.Byte(1)]  # Report Protocol (default)

    def ReadValueInternal(self, options):
        if self.debug:
            log(f"  [GATT] ProtocolMode read -> {int(self.value[0])}")
        return self.value

    def WriteValueInternal(self, value, options):
        val = int.from_bytes(bytes(value), "little")
        if val not in (0, 1):
            raise InvalidArgsException()
        self.value = [dbus.Byte(val)]
        if self.debug:
            log(f"  [GATT] ProtocolMode write -> {val}")


class ReportMapCharacteristic(Characteristic):
    def __init__(self, bus, index, service, debug=False):
        super().__init__(
            bus,
            index,
            BLE_UUID_CHR_HID_REPORT_MAP,
            ["read", "encrypt-read"],
            service,
        )
        self.debug = debug
        self.value = [dbus.Byte(b) for b in REPORT_MAP]

    def ReadValueInternal(self, options):
        if self.debug:
            log(f"  [GATT] ReportMap read ({len(REPORT_MAP)} bytes)")
        return self.value


class HIDInformationCharacteristic(Characteristic):
    def __init__(self, bus, index, service, debug=False):
        super().__init__(
            bus,
            index,
            BLE_UUID_CHR_HID_INFO,
            ["read", "encrypt-read"],
            service,
        )
        self.debug = debug
        self.value = [dbus.Byte(b) for b in HID_INFO]

    def ReadValueInternal(self, options):
        if self.debug:
            log(f"  [GATT] HIDInfo read -> {HID_INFO.hex()}")
        return self.value


class HIDControlPointCharacteristic(Characteristic):
    """HOGP HID Control Point (0x2A4C): 0 = Suspend, 1 = Exit Suspend."""

    def __init__(self, bus, index, service, debug=False):
        super().__init__(
            bus,
            index,
            BLE_UUID_CHR_HID_CONTROL_POINT,
            ["write-without-response", "encrypt-write"],
            service,
        )
        self.debug = debug
        self.suspended = False

    def WriteValueInternal(self, value, options):
        val = int.from_bytes(bytes(value), "little")
        if val == 0:
            self.suspended = True
        elif val == 1:
            self.suspended = False
        else:
            raise NotSupportedException()
        if self.debug:
            state = "suspend" if self.suspended else "exit-suspend"
            log(f"  [GATT] HIDControlPoint write -> {val} ({state})")


class ReportCharacteristic(Characteristic):
    """HID report characteristic (input notify or output write).

    Payload does NOT include the Report ID; HOGP carries Report ID and
    Report Type in the Report Reference descriptor (UUID 0x2908).
    """

    def __init__(
        self,
        bus,
        index,
        service,
        report_id,
        report_size,
        report_type=REPORT_TYPE_INPUT,
        label="report",
        on_notify_change=None,
        debug=False,
    ):
        if report_type == REPORT_TYPE_OUTPUT:
            flags = ["read", "write", "write-without-response", "encrypt-read", "encrypt-write"]
        else:
            flags = ["read", "notify", "encrypt-read", "encrypt-notify"]
        super().__init__(bus, index, BLE_UUID_CHR_HID_REPORT, flags, service)
        self.report_id = int(report_id)
        self.report_type = int(report_type)
        self.label = label
        self.debug = debug
        self.value = [dbus.Byte(0)] * report_size
        self.notify_count = 0
        self.dropped_count = 0
        self._warned_not_notifying = False
        self._on_notify_change = on_notify_change
        self.report_ref = ReportReferenceDescriptor(bus, 0, self, report_id, report_type)

    def ReadValueInternal(self, options):
        if self.debug:
            log(f"  [GATT] {self.label} read -> {bytes(self.value).hex()}")
        return self.value

    def WriteValueInternal(self, value, options):
        raw = bytes(value)
        self.value = [dbus.Byte(b) for b in raw]
        if self.debug:
            log(f"  [GATT] {self.label} write -> {raw.hex()}")

    def _set_notifying(self, enabled):
        super()._set_notifying(enabled)
        if enabled:
            self._warned_not_notifying = False

    def set_hid_report(self, data):
        """Set the report value and notify peer if subscribed.

        Returns True when the notification was emitted over D-Bus.
        """
        raw = bytes(data)
        self.value = [dbus.Byte(b) for b in raw]
        sent = self.notify_update(raw)
        if sent:
            self.notify_count += 1
        else:
            self.dropped_count += 1
            if not self._warned_not_notifying or self.debug:
                self._warned_not_notifying = True
                log(
                    f"  WARN: {self.label} report dropped — tablet has not "
                    "subscribed to HID notifications yet (LE HID not active)."
                )
        return sent


class ReportReferenceDescriptor(Descriptor):
    """Report Reference descriptor (0x2908): [Report ID, Report Type]."""

    def __init__(self, bus, index, characteristic, report_id, report_type=REPORT_TYPE_INPUT):
        super().__init__(
            bus,
            index,
            BLE_UUID_DESC_REPORT_REFERENCE,
            ["read", "encrypt-read"],
            characteristic,
        )
        self.value = [dbus.Byte(report_id), dbus.Byte(report_type)]

    def ReadValueInternal(self, options):
        return self.value


# ---------------------------------------------------------------------------
# Device Information Service (0x180A) — HOGP requires PnP ID here
# ---------------------------------------------------------------------------
class ManufacturerNameCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_MANUFACTURER_NAME, ["read"], service)
        self.value = [dbus.Byte(b) for b in b"connect-tablet"]

    def ReadValueInternal(self, options):
        return self.value


class ModelNumberCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_MODEL_NUMBER, ["read"], service)
        self.value = [dbus.Byte(b) for b in b"connect-tablet"]

    def ReadValueInternal(self, options):
        return self.value


class PNPCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_PNP_ID, ["read"], service)
        self.value = [dbus.Byte(b) for b in PNP_ID]

    def ReadValueInternal(self, options):
        return self.value


# ---------------------------------------------------------------------------
# Battery Service (0x180F)
# ---------------------------------------------------------------------------
def read_battery_level(pattern="/sys/class/power_supply/BAT*/capacity"):
    for path in sorted(glob.glob(pattern)):
        try:
            with open(path) as fh:
                level = int(fh.read().strip())
                return max(0, min(100, level))
        except (OSError, ValueError):
            continue
    return 100


class BatteryLevelCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_BATTERY_LEVEL, ["read", "notify"], service)

    def ReadValueInternal(self, options):
        return [dbus.Byte(read_battery_level())]


# ---------------------------------------------------------------------------
# LE Advertisement
# ---------------------------------------------------------------------------
class Advertisement(dbus.service.Object):
    def __init__(self, bus, index, advertising_type, alias):
        self.path = ADV_PATH
        self.bus = bus
        self.ad_type = advertising_type
        self.service_uuids = [BLE_UUID_HID]
        self.include_tx_power = dbus.Boolean(True)
        self.discoverable = dbus.Boolean(True)
        self.local_name = alias
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        properties = {
            "Type": self.ad_type,
            "ServiceUUIDs": dbus.Array(self.service_uuids, signature="s"),
            "LocalName": self.local_name,
            "Appearance": dbus.UInt16(APPEARANCE_KEYBOARD),
            "IncludeTxPower": self.include_tx_power,
        }
        if self.discoverable:
            properties["Discoverable"] = dbus.Boolean(True)
        return {"org.bluez.LEAdvertisement1": properties}

    def get_path(self):
        return dbus.ObjectPath(self.path)

    # BlueZ calls org.freedesktop.DBus.Properties.GetAll when registering the
    # advertisement. Without it, BlueZ broadcasts zero bytes of adv data.
    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}"
    )
    def GetAll(self, interface):
        if interface != "org.bluez.LEAdvertisement1":
            raise InvalidArgsException()
        return self.get_properties()["org.bluez.LEAdvertisement1"]

    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="ss", out_signature="v"
    )
    def Get(self, interface, prop):
        props = self.GetAll(interface)
        if prop not in props:
            raise InvalidArgsException()
        return props[prop]

    @dbus.service.method(
        "org.bluez.LEAdvertisement1", in_signature="", out_signature=""
    )
    def Release(self):
        log("  Advertisement released.")


# ---------------------------------------------------------------------------
# Pairing agent (NoInputNoOutput — Just Works pairing)
# ---------------------------------------------------------------------------
class Agent(dbus.service.Object):
    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self):
        log("  Agent released.")

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        log(f"  Agent.AuthorizeService({device}, {uuid})")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        log(f"  Agent.RequestPinCode({device})")
        return "0000"

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        import random

        passkey = random.randint(0, 999999)
        log(f"  Agent.RequestPasskey({device}) -> {passkey:06d}")
        return dbus.UInt32(passkey)

    @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        log(f"  Agent.DisplayPasskey({device}, {passkey:06d}, entered={entered})")

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        log(f"  Agent.RequestConfirmation({device}, {passkey:06d})")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        log(f"  Agent.RequestAuthorization({device})")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        log("  Agent.Cancel")


def _notify(title, body):
    try:
        os.spawnlp(
            os.P_NOWAIT, "notify-send", "notify-send", "-a", "connect-tablet", title, body
        )
    except Exception:
        pass


def build_gatt_application(bus, on_notify_change=None, debug=False):
    """Build the HOGP GATT application (HID + DIS + Battery services)."""
    app = Application(bus)

    # Device Information Service (0x180A) with PnP ID per HOGP 1.0
    dis_svc = Service(bus, 1, BLE_UUID_DIS, True)
    dis_svc.add_characteristic(ManufacturerNameCharacteristic(bus, 0, dis_svc))
    dis_svc.add_characteristic(ModelNumberCharacteristic(bus, 1, dis_svc))
    dis_svc.add_characteristic(PNPCharacteristic(bus, 2, dis_svc))
    app.add_service(dis_svc)

    # HID Service (0x1812)
    hid_svc = Service(bus, 2, BLE_UUID_HID, True)
    hid_info = HIDInformationCharacteristic(bus, 0, hid_svc, debug=debug)
    report_map = ReportMapCharacteristic(bus, 1, hid_svc, debug=debug)
    protocol_mode = ProtocolModeCharacteristic(bus, 2, hid_svc, debug=debug)
    keyboard_report = ReportCharacteristic(
        bus,
        3,
        hid_svc,
        REPORT_ID_KEYBOARD,
        8,
        report_type=REPORT_TYPE_INPUT,
        label="keyboard input",
        on_notify_change=on_notify_change,
        debug=debug,
    )
    keyboard_led_report = ReportCharacteristic(
        bus,
        4,
        hid_svc,
        REPORT_ID_KEYBOARD,
        1,
        report_type=REPORT_TYPE_OUTPUT,
        label="keyboard LED output",
        debug=debug,
    )
    mouse_report = ReportCharacteristic(
        bus,
        5,
        hid_svc,
        REPORT_ID_MOUSE,
        4,
        report_type=REPORT_TYPE_INPUT,
        label="mouse input",
        on_notify_change=on_notify_change,
        debug=debug,
    )
    hid_control_point = HIDControlPointCharacteristic(bus, 6, hid_svc, debug=debug)

    hid_svc.add_characteristic(hid_info)
    hid_svc.add_characteristic(report_map)
    hid_svc.add_characteristic(protocol_mode)
    hid_svc.add_characteristic(keyboard_report)
    hid_svc.add_characteristic(keyboard_led_report)
    hid_svc.add_characteristic(mouse_report)
    hid_svc.add_characteristic(hid_control_point)

    keyboard_report.add_descriptor(keyboard_report.report_ref)
    keyboard_led_report.add_descriptor(keyboard_led_report.report_ref)
    mouse_report.add_descriptor(mouse_report.report_ref)
    app.add_service(hid_svc)

    # Battery Service (0x180F)
    bat_svc = Service(bus, 3, BLE_UUID_BATTERY, True)
    bat_svc.add_characteristic(BatteryLevelCharacteristic(bus, 0, bat_svc))
    app.add_service(bat_svc)

    return app, keyboard_report, mouse_report, keyboard_led_report


def _log_existing_devices(bus):
    try:
        om = dbus.Interface(
            bus.get_object("org.bluez", "/"), "org.freedesktop.DBus.ObjectManager"
        )
        objects = om.GetManagedObjects()
    except dbus.exceptions.DBusException:
        return
    for path, ifaces in sorted(objects.items()):
        dev = ifaces.get("org.bluez.Device1")
        if not dev:
            continue
        if bool(dev.get("Connected", False)):
            name = str(dev.get("Alias") or dev.get("Name") or path)
            log(f"  Already connected device: {name} ({path})")
            log(
                "  NOTE: If this is your tablet and HID notifications do not start, "
                "it may only be connected over BR/EDR (audio/AVRCP). "
                "Forget it on the tablet and pair again as a BLE keyboard."
            )


def run_adapter(
    keyboard_path,
    mouse_path,
    touchpad_path,
    alias,
    mode,
    mode_help,
    start_tablet=False,
    debug=False,
    allow_unsubscribed=False,
):
    try:
        lock = InstanceLock().acquire()
    except RuntimeError as exc:
        log(f"FATAL: {exc}")
        return 1

    bus = dbus.SystemBus()
    mainloop = GLib.MainLoop()
    keyboard = None
    adv_manager = None
    gatt_manager = None
    agent_manager = None
    agent_registered = False
    adv = None
    app = None
    prev_alias = None
    exit_code = 0

    try:
        adapter_obj = bus.get_object("org.bluez", "/org/bluez/hci0")
        props = dbus.Interface(adapter_obj, "org.freedesktop.DBus.Properties")
        adapter_addr = str(props.Get("org.bluez.Adapter1", "Address"))
        prev_alias = str(props.Get("org.bluez.Adapter1", "Alias"))
    except dbus.exceptions.DBusException as exc:
        log(f"FATAL: cannot reach Bluetooth adapter /org/bluez/hci0: {exc}")
        lock.release()
        return 1

    section("connect-tablet starting")
    log(f"  Adapter: {adapter_addr} (previous alias: {prev_alias})")
    log(f"  Mode: {mode}")
    log(f"  {mode_help}")
    log(f"  Keyboard: {keyboard_path}")
    log(f"  Mouse: {mouse_path or '(none)'}")
    log(f"  Touchpad: {touchpad_path or '(none)'}")
    log(f"  Advertised as: {alias}")
    log("  Starts in LAPTOP mode. Typing stays on this computer.")
    log("  After the tablet subscribes over BLE HID, press Ctrl+Alt+K to switch.")

    def prop_set(name, value):
        props.Set(
            "org.bluez.Adapter1",
            name,
            dbus.Boolean(value) if isinstance(value, bool) else value,
        )

    try:
        prop_set("Powered", True)
        prop_set("Alias", dbus.String(alias))
        prop_set("Discoverable", True)
        prop_set("DiscoverableTimeout", dbus.UInt32(0))
        prop_set("Pairable", True)
    except dbus.exceptions.DBusException as exc:
        log(f"WARN: could not configure adapter properties: {exc}")

    def on_notify_change(char, enabled):
        state = "SUBSCRIBED" if enabled else "UNSUBSCRIBED"
        log(f"  BLE HID {char.label} notifications {state}")
        if char.report_id == REPORT_ID_KEYBOARD:
            if enabled:
                _notify(
                    "Tablet HID ready",
                    "Keyboard notifications active. Press Ctrl+Alt+K to type on the tablet.",
                )
            elif keyboard is not None:
                keyboard.on_disconnect()

    app, report, mouse_report, _led_report = build_gatt_application(
        bus, on_notify_change=on_notify_change, debug=debug
    )

    try:
        keyboard = InputSwitcher(
            keyboard_path,
            mouse_path,
            touchpad_path,
            report,
            mouse_report,
            log=log,
            debug=debug,
            start_tablet=start_tablet,
            mode=mode,
            require_subscription=not allow_unsubscribed,
        )
        keyboard.open()
    except OSError as exc:
        log(f"FATAL: cannot open input device: {exc}")
        log("  Run ./scripts/install.sh, then log out and back in.")
        lock.release()
        return 1

    gatt_manager = dbus.Interface(
        bus.get_object("org.bluez", "/org/bluez/hci0"), "org.bluez.GattManager1"
    )
    adv_manager = dbus.Interface(
        bus.get_object("org.bluez", "/org/bluez/hci0"), "org.bluez.LEAdvertisingManager1"
    )
    adv = Advertisement(bus, 0, "peripheral", alias)

    def _on_adv_registered():
        log(f"  Advertisement registered as {alias!r}.")
        _log_existing_devices(bus)

    def _on_adv_error(err):
        log(f"  WARN: RegisterAdvertisement error: {err}")

    def _on_gatt_registered():
        log("  GattApplication registered.")
        try:
            adv_manager.RegisterAdvertisement(
                adv.get_path(),
                {},
                reply_handler=_on_adv_registered,
                error_handler=_on_adv_error,
            )
        except dbus.exceptions.DBusException as exc:
            log(f"  WARN: RegisterAdvertisement failed: {exc}")

    def _on_gatt_error(err):
        nonlocal exit_code
        log(f"  FATAL: RegisterApplication error: {err}")
        exit_code = 1
        mainloop.quit()

    try:
        gatt_manager.RegisterApplication(
            app.get_path(),
            {},
            reply_handler=_on_gatt_registered,
            error_handler=_on_gatt_error,
        )
    except dbus.exceptions.DBusException as exc:
        log(f"FATAL: RegisterApplication failed: {exc}")
        keyboard.close()
        lock.release()
        return 1

    try:
        agent = Agent(bus, AGENT_PATH)  # noqa: F841 - keep object exported
        agent_manager = dbus.Interface(
            bus.get_object("org.bluez", "/org/bluez"), "org.bluez.AgentManager1"
        )
        agent_manager.RegisterAgent(AGENT_PATH, "NoInputNoOutput")
        agent_manager.RequestDefaultAgent(AGENT_PATH)
        agent_registered = True
        log("  Pairing agent registered (Just Works).")
    except dbus.exceptions.DBusException as exc:
        log(f"WARN: pairing agent registration failed: {exc}")

    def io_readable():
        try:
            keyboard.process_events()
        except Exception as exc:
            log(f"FATAL: input loop failed: {exc}")
            try:
                keyboard.close()
            except Exception:
                pass
            mainloop.quit()
            return False
        return True

    def properties_changed(interface, changed, invalidated, path):
        if interface != "org.bluez.Device1":
            return
        interesting = [k for k in ("Connected", "Paired", "Bonded", "ServicesResolved") if k in changed]
        if not interesting:
            return
        summary = ", ".join(f"{k}={bool(changed[k])}" for k in interesting)
        log(f"  Device {path}: {summary}")
        if "Connected" in changed:
            connected = bool(changed["Connected"])
            if connected:
                if report.notifying:
                    log("  Tablet HID notifications are active. Press Ctrl+Alt+K to switch.")
                else:
                    log(
                        "  Waiting for tablet to subscribe to BLE HID notifications "
                        "(StartNotify)..."
                    )
                    _notify(
                        "Bluetooth device connected",
                        "Waiting for BLE HID subscription before enabling tablet mode.",
                    )
            else:
                keyboard.on_disconnect()

    bus.add_signal_receiver(
        properties_changed,
        dbus_interface="org.freedesktop.DBus.Properties",
        signal_name="PropertiesChanged",
        path_keyword="path",
    )

    GLib.timeout_add(8, io_readable)

    section("Ready")
    log(f"  Advertising as {alias}")
    log("  1. Pair/connect this device from the tablet Bluetooth settings.")
    log("  2. Wait for 'BLE HID keyboard input notifications SUBSCRIBED'.")
    log("  3. Press Ctrl+Alt+K to switch the keyboard to the tablet.")
    log("  4. Press Ctrl+Alt+K again to bring it back to the laptop.")
    log("  If no subscription appears, forget the old bond on the tablet and pair again.")
    log("  Ctrl-C to stop.")
    _notify(
        "connect-tablet ready",
        "Laptop mode is on. Pair/connect the tablet, then press Ctrl+Alt+K.",
    )

    def _stop(*_args):
        mainloop.quit()

    signal.signal(signal.SIGINT, _stop)
    signal.signal(signal.SIGTERM, _stop)
    try:
        mainloop.run()
    except KeyboardInterrupt:
        pass
    finally:
        if adv_manager is not None and adv is not None:
            try:
                adv_manager.UnregisterAdvertisement(adv.get_path())
            except Exception:
                pass
        if gatt_manager is not None and app is not None:
            try:
                gatt_manager.UnregisterApplication(app.get_path())
            except Exception:
                pass
        if agent_registered and agent_manager is not None:
            try:
                agent_manager.UnregisterAgent(AGENT_PATH)
            except Exception:
                pass
        if prev_alias and prev_alias != alias:
            try:
                prop_set("Alias", dbus.String(prev_alias))
            except Exception:
                pass
        if keyboard is not None:
            keyboard.close()
        lock.release()
        log("Stopped. Input is back on the laptop.")
    return exit_code
