"""BLE HID-over-GATT peripheral for keyboard and mouse reports.

The GATT/BlueZ layer is derived from bt-keyboard-adapter (MIT, GwynTel).
Laptop/tablet switching, device modes, and runtime hardening are part of
connect-tablet.
"""

import dbus
import dbus.exceptions
import dbus.mainloop.glib
import dbus.service
import os
import signal
import sys
import time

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
BLE_UUID_GAP = "00001800-0000-1000-8000-00805f9b34fb"
BLE_UUID_GATT = "00001801-0000-1000-8000-00805f9b34fb"
BLE_UUID_HID = "00001812-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_REPORT_MAP = "00002a4b-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_INFO = "00002a4a-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_CONTROL_POINT = "00002a4c-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_HID_REPORT = "00002a4d-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_PROTOCOL_MODE = "00002a4e-0000-1000-8000-00805f9b34fb"
BLE_UUID_CHR_PNP_ID = "00002a50-0000-1000-8000-00805f9b34fb"
BLE_UUID_APPEARANCE = "00002a01-0000-1000-8000-00805f9b34fb"
BLE_UUID_DEVICE_NAME = "00002a00-0000-1000-8000-00805f9b34fb"
BLE_UUID_DIS = "0000180a-0000-1000-8000-00805f9b34fb"
BLE_UUID_MANUFACTURER_NAME = "00002a29-0000-1000-8000-00805f9b34fb"
BLE_UUID_MODEL_NUMBER = "00002a24-0000-1000-8000-00805f9b34fb"
BLE_UUID_BATTERY = "0000180f-0000-1000-8000-00805f9b34fb"
BLE_UUID_BATTERY_LEVEL = "00002a19-0000-1000-8000-00805f9b34fb"

SERVICE_APP_PATH = "/com/connecttablet/hid"
SERVICE_PATH = "/com/connecttablet/hid/service"
ADV_PATH = "/com/connecttablet/hid/advertisement"
AGENT_PATH = "/com/connecttablet/hid/agent"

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

# HID Information value: bcdHID=1.11, country=0, flags: normally connectable
HID_INFO = bytes([0x11, 0x01, 0x00, 0x01])

# PnP information, compatible with a generic USB keyboard
PNP_ID = bytes([0x01, 0x05, 0xAC, 0x01, 0x34, 0x12, 0x00, 0x01])

# Appearance for HID keyboard = 961 (0x03C1)
APPEARANCE_KEYBOARD = 0x03C1


# ---------------------------------------------------------------------------
# D-Bus exception helper for GATT characteristic permission errors
# ---------------------------------------------------------------------------
class InvalidArgsException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.freedesktop.DBus.Error.InvalidArgs"


class NotSupportedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.NotSupported"


class FailedException(dbus.exceptions.DBusException):
    _dbus_error_name = "org.bluez.Error.Failed"


# ---------------------------------------------------------------------------
# GATT Service, Characteristics
# ---------------------------------------------------------------------------
# Low-level D-Bus objects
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
            chrs = service.get_characteristics()
            for ch in chrs:
                response[ch.get_path()] = ch.get_properties()
                descs = ch.get_descriptors()
                for desc in descs:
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
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        return {
            "org.bluez.GattCharacteristic1": {
                "UUID": self.uuid,
                "Service": self.service.get_path(),
                "Flags": self.flags,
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
        raise NotSupportedException

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="", out_signature=""
    )
    def StartNotify(self):
        self.notifying = True

    @dbus.service.method(
        "org.bluez.GattCharacteristic1", in_signature="", out_signature=""
    )
    def StopNotify(self):
        self.notifying = False

    @dbus.service.signal("org.freedesktop.DBus.Properties", signature="sa{sv}as")
    def PropertiesChanged(self, interface, changed, invalidated):
        pass

    def send_notification(self, data):
        if not self.notifying:
            return
        value = dbus.Array([dbus.Byte(b) for b in data], signature="y")
        self.PropertiesChanged(
            "org.bluez.GattCharacteristic1", {"Value": value}, []
        )

    def notify_update(self, data):
        """Emit PropertiesChanged so BlueZ forwards a notification to the peer."""
        if not self.notifying:
            return
        # CRITICAL: BlueZ expects a Python list of dbus.Byte, NOT dbus.Array.
        # The D-Bus type system auto-infers 'ay' from a list of bytes,
        # but dbus.Array(signature="y") can produce variant wrapping issues
        # in the {sv} dict that PropertiesChanged expects.
        value = [dbus.Byte(b) for b in data]
        self._value = value
        self.PropertiesChanged(
            "org.bluez.GattCharacteristic1",
            {"Value": value},
            [],
        )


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
        return dbus.Array(
            [dbus.Byte(b) for b in self.ReadValueInternal(options)], signature="y"
        )

    def ReadValueInternal(self, options):
        raise NotSupportedException


# ---------------------------------------------------------------------------
# The concrete HID characteristics
# ---------------------------------------------------------------------------
class ProtocolModeCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_PROTOCOL_MODE, ["read", "encrypt-read", "encrypt-write"], service)
        self.value = [dbus.Byte(1)]  # Report Protocol (default is report mode)

    def ReadValueInternal(self, options):
        return self.value

    def WriteValueInternal(self, value, options):
        val = int.from_bytes(bytes(value), "little")
        if val not in (0, 1):
            raise InvalidArgsException()
        self.value = [dbus.Byte(val)]


class ReportMapCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_HID_REPORT_MAP, ["read", "encrypt-read"], service)
        self.value = [dbus.Byte(b) for b in REPORT_MAP]

    def ReadValueInternal(self, options):
        return self.value


class HIDInformationCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_HID_INFO, ["read", "encrypt-read"], service)
        self.value = [dbus.Byte(b) for b in HID_INFO]

    def ReadValueInternal(self, options):
        return self.value


class HIDControlPointCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_HID_CONTROL_POINT, ["write", "encrypt-write"], service)

    def WriteValueInternal(self, value, options):
        val = int.from_bytes(bytes(value), "little")
        # Only SUSPEND (0) is defined; other values are reserved
        if val != 0:
            raise NotSupportedException()


class ReportCharacteristic(Characteristic):
    """HID input report (notify). Payload does not include the Report ID."""

    def __init__(self, bus, index, service, report_id, report_size, report_type="input"):
        flags_enable_notify = ["read", "notify", "encrypt-read", "encrypt-notify"]
        super().__init__(
            bus, index, BLE_UUID_CHR_HID_REPORT, flags_enable_notify, service
        )
        self.report_id = dbus.Byte(report_id)
        self.report_type = report_type
        self.value = [dbus.Byte(0)] * report_size
        self.ccd = None
        self.report_ref = ReportReferenceDescriptor(bus, 0, self, report_id)

    def ReadValueInternal(self, options):
        return self.value

    def WriteValueInternal(self, value, options):
        self.value = [dbus.Byte(b) for b in bytes(value)]

    def set_hid_report(self, data):
        """Set the report value and notify peer if subscribed."""
        self.value = [dbus.Byte(b) for b in data]
        self.notify_update(data)


class ReportReferenceDescriptor(Descriptor):
    """Report Reference descriptor (Report ID + Report Type)."""

    def __init__(self, bus, index, characteristic, report_id):
        super().__init__(
            bus, index, "00002908-0000-1000-8000-00805f9b34fb", ["read", "encrypt-read"], characteristic
        )
        # Report Type = 1 (Input)
        self.value = [dbus.Byte(report_id), dbus.Byte(1)]

    def ReadValueInternal(self, options):
        return self.value


class CCCDDescriptor(Descriptor):
    """Client Characteristic Configuration Descriptor for notifications."""

    def __init__(self, bus, index, characteristic):
        super().__init__(
            bus, index, "00002902-0000-1000-8000-00805f9b34fb", ["read", "write"],
            characteristic,
        )
        self.value = [dbus.Byte(0x00), dbus.Byte(0x00)]

    def ReadValueInternal(self, options):
        return self.value

    def WriteValueInternal(self, value, options):
        self.value = bytes(value)
        self.characteristic.notifying = self.value[0] == 0x01


class PNPCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_CHR_PNP_ID, ["read", "encrypt-read"], service)
        self.value = [dbus.Byte(b) for b in PNP_ID]

    def ReadValueInternal(self, options):
        return self.value


# --------------------------------------------------------------------------- #
# Device Information Service (0x180A) characteristics
# iOS requires DIS to be present for HOGP devices.
# --------------------------------------------------------------------------- #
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


# --------------------------------------------------------------------------- #
# Battery Service (0x180F) characteristics
# Required by HOGP spec. iOS/macOS won't enumerate HID device without it.
# Reads live battery level from /sys/class/power_supply/BAT*/capacity.
# --------------------------------------------------------------------------- #
class BatteryLevelCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_BATTERY_LEVEL, ["read", "notify"], service)

    def ReadValueInternal(self, options):
        try:
            with open("/sys/class/power_supply/BAT0/capacity") as f:
                level = int(f.read().strip())
        except (OSError, ValueError):
            level = 100
        return [dbus.Byte(level)]


class AppearanceCharacteristic(Characteristic):
    def __init__(self, bus, index, service):
        super().__init__(bus, index, BLE_UUID_APPEARANCE, ["read"], service)
        self.value = [
            dbus.Byte(APPEARANCE_KEYBOARD & 0xFF),
            dbus.Byte((APPEARANCE_KEYBOARD >> 8) & 0xFF),
        ]

    def ReadValueInternal(self, options):
        return self.value


class DeviceNameCharacteristic(Characteristic):
    def __init__(self, bus, index, service, name):
        super().__init__(bus, index, BLE_UUID_DEVICE_NAME, ["read"], service)
        self.value = [dbus.Byte(b) for b in name.encode("utf-8")]

    def ReadValueInternal(self, options):
        return self.value


# ---------------------------------------------------------------------------
# LE Advertisement
# ---------------------------------------------------------------------------
class Advertisement(dbus.service.Object):
    def __init__(self, bus, index, advertising_type, alias):
        self.path = ADV_PATH
        self.bus = bus
        self.ad_type = advertising_type
        self.service_uuids = [BLE_UUID_HID]
        self.manufacturer_data = None
        self.solicit_uuids = None
        self.service_data = None
        self.include_tx_power = dbus.Boolean(True)
        self.discoverable = dbus.Boolean(True)
        self.local_name = alias
        dbus.service.Object.__init__(self, bus, self.path)

    def get_properties(self):
        properties = dict()
        properties["Type"] = self.ad_type
        properties["ServiceUUIDs"] = dbus.Array(self.service_uuids, signature="s")
        properties["LocalName"] = self.local_name
        properties["Appearance"] = dbus.UInt16(APPEARANCE_KEYBOARD)
        properties["IncludeTxPower"] = self.include_tx_power
        if self.discoverable:
            properties["Discoverable"] = True
        return {"org.bluez.LEAdvertisement1": properties}

    def get_path(self):
        return dbus.ObjectPath(self.path)

    # BlueZ reads this object's advertisement properties (Type, ServiceUUIDs,
    # LocalName, Appearance, ...) via a GDBus proxy that calls standard
    # org.freedesktop.DBus.Properties.GetAll on this path at registration
    # time (src/advertising.c: advertisement_proxy_added -> parse_advertisement
    # -> g_dbus_proxy_get_property, backed by GDBusClient's own GetAll call).
    # Without this method, that GetAll has nothing to answer, BlueZ's proxy
    # cache stays empty, and RegisterAdvertisement + LE Set Extended
    # Advertising Enable both report Success while broadcasting zero bytes
    # of actual advertising data (confirmed via btmon: "Advertising data
    # length: 0") — the device is "advertising" but invisible/unidentifiable
    # to anything scanning for it.
    @dbus.service.method(
        "org.freedesktop.DBus.Properties", in_signature="s", out_signature="a{sv}"
    )
    def GetAll(self, interface):
        if interface != "org.bluez.LEAdvertisement1":
            raise InvalidArgsException()
        return self.get_properties()["org.bluez.LEAdvertisement1"]

    # Required by the LEAdvertisement1 interface — BlueZ calls this when the
    # advertisement is unregistered/released. Missing it doesn't cause the
    # zero-length bug above, but its absence is a separate real gap in the
    # interface contract.
    @dbus.service.method(
        "org.bluez.LEAdvertisement1", in_signature="", out_signature=""
    )
    def Release(self):
        print("Advertisement released")


# ---------------------------------------------------------------------------
# Pairing agent (NoInputNoOutput — just works pairing)
# ---------------------------------------------------------------------------
class Agent(dbus.service.Object):
    @dbus.service.method(
        "org.bluez.Agent1", in_signature="", out_signature=""
    )
    def Release(self):
        print("Agent.Release")

    @dbus.service.method(
        "org.bluez.Agent1", in_signature="os", out_signature=""
    )
    def AuthorizeService(self, device, uuid):
        print(f"Agent.AuthorizeService({device}, {uuid})")
        return

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        print(f"Agent.RequestPinCode({device})")
        return "0000"

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        # Generate a random 6-digit passkey that the user will see and
        # confirm on the phone. DisplayOnly capability means we can show
        # a passkey but cannot accept input.
        import random
        passkey = random.randint(0, 999999)
        print(f"Agent.RequestPasskey({device}) → {passkey:06d}")
        print(f"  >>> If prompted on phone, enter: {passkey:06d}")
        return dbus.UInt32(passkey)

    @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        print(f"Agent.DisplayPasskey({device}, {passkey:06d}, entered={entered})")

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        print(f"Agent.RequestConfirmation({device}, {passkey:06d})")
        print(f"  >>> Confirm this matches your phone: {passkey:06d}")
        return

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        print(f"Agent.RequestAuthorization({device})")
        return

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        print("Agent.Cancel")


def _notify(title, body):
    try:
        os.spawnlp(os.P_NOWAIT, "notify-send", "notify-send", "-a", "connect-tablet", title, body)
    except Exception:
        pass


def run_adapter(
    keyboard_path,
    mouse_path,
    touchpad_path,
    alias,
    mode,
    mode_help,
    start_tablet=False,
    debug=False,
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
    adv = None
    app = None

    try:
        adapter_obj = bus.get_object("org.bluez", "/org/bluez/hci0")
        props = dbus.Interface(adapter_obj, "org.freedesktop.DBus.Properties")
        adapter_addr = str(props.Get("org.bluez.Adapter1", "Address"))
    except dbus.exceptions.DBusException as exc:
        log(f"FATAL: cannot reach Bluetooth adapter /org/bluez/hci0: {exc}")
        lock.release()
        return 1

    section("connect-tablet starting")
    log(f"  Adapter: {adapter_addr}")
    log(f"  Mode: {mode}")
    log(f"  {mode_help}")
    log(f"  Keyboard: {keyboard_path}")
    log(f"  Mouse: {mouse_path or '(none)'}")
    log(f"  Touchpad: {touchpad_path or '(none)'}")
    log(f"  Advertised as: {alias}")
    log("  Starts in LAPTOP mode. Typing stays on this computer.")
    log("  After the tablet connects, press Ctrl+Alt+K to send input to the tablet.")

    def prop_set(name, value):
        props.Set(
            "org.bluez.Adapter1",
            name,
            dbus.Boolean(value) if isinstance(value, bool) else value,
        )

    try:
        prop_set("Powered", True)
        prop_set("Discoverable", True)
        prop_set("DiscoverableTimeout", dbus.UInt32(0))
        prop_set("Pairable", True)
    except dbus.exceptions.DBusException as exc:
        log(f"WARN: could not power/enable adapter: {exc}")

    app = Application(bus)

    hid_svc = Service(bus, 2, BLE_UUID_HID, True)
    hid_info = HIDInformationCharacteristic(bus, 0, hid_svc)
    report_map = ReportMapCharacteristic(bus, 1, hid_svc)
    protocol_mode = ProtocolModeCharacteristic(bus, 2, hid_svc)
    report = ReportCharacteristic(bus, 3, hid_svc, REPORT_ID_KEYBOARD, 8)
    mouse_report = ReportCharacteristic(bus, 4, hid_svc, REPORT_ID_MOUSE, 4)
    hid_control_point = HIDControlPointCharacteristic(bus, 5, hid_svc)
    pnp = PNPCharacteristic(bus, 6, hid_svc)
    hid_svc.add_characteristic(hid_info)
    hid_svc.add_characteristic(report_map)
    hid_svc.add_characteristic(protocol_mode)
    hid_svc.add_characteristic(report)
    hid_svc.add_characteristic(mouse_report)
    hid_svc.add_characteristic(hid_control_point)
    hid_svc.add_characteristic(pnp)
    report.add_descriptor(report.report_ref)
    mouse_report.add_descriptor(mouse_report.report_ref)
    app.add_service(hid_svc)

    dis_svc = Service(bus, 1, BLE_UUID_DIS, True)
    manufacturer = ManufacturerNameCharacteristic(bus, 0, dis_svc)
    model = ModelNumberCharacteristic(bus, 1, dis_svc)
    dis_svc.add_characteristic(manufacturer)
    dis_svc.add_characteristic(model)
    app.add_service(dis_svc)

    bat_svc = Service(bus, 3, BLE_UUID_BATTERY, True)
    bat_level = BatteryLevelCharacteristic(bus, 0, bat_svc)
    bat_svc.add_characteristic(bat_level)
    app.add_service(bat_svc)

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
    try:
        gatt_manager.RegisterApplication(
            app.get_path(),
            {},
            reply_handler=lambda: log("  GattApplication registered."),
            error_handler=lambda e: log(f"  RegisterApplication error: {e}"),
        )
    except dbus.exceptions.DBusException as exc:
        log(f"FATAL: RegisterApplication failed: {exc}")
        keyboard.close()
        lock.release()
        return 1

    time.sleep(0.5)

    adv = Advertisement(bus, 0, "peripheral", alias)
    adv_manager = dbus.Interface(
        bus.get_object("org.bluez", "/org/bluez/hci0"), "org.bluez.LEAdvertisingManager1"
    )
    try:
        adv_manager.RegisterAdvertisement(
            adv.get_path(),
            {},
            reply_handler=lambda: log("  Advertisement registered."),
            error_handler=lambda e: log(f"  Advertisement error: {e}"),
        )
    except dbus.exceptions.DBusException as exc:
        log(f"WARN: RegisterAdvertisement failed: {exc}")

    try:
        agent = Agent(bus, AGENT_PATH)
        agent_manager = dbus.Interface(
            bus.get_object("org.bluez", "/org/bluez"), "org.bluez.AgentManager1"
        )
        agent_manager.RegisterAgent(AGENT_PATH, "NoInputNoOutput")
        agent_manager.RequestDefaultAgent(AGENT_PATH)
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
        if interface != "org.bluez.Device1" or "Connected" not in changed:
            return
        connected = bool(changed["Connected"])
        log(f"  Device {path} connected={connected}")
        if connected:
            log("  Tablet connected. Press Ctrl+Alt+K to send input to the tablet.")
            _notify(
                "Tablet connected",
                "Press Ctrl+Alt+K to send the keyboard to the tablet.",
            )
        else:
            keyboard.on_disconnect()

    bus.add_signal_receiver(
        properties_changed,
        dbus_interface="org.freedesktop.DBus.Properties",
        signal_name="PropertiesChanged",
        path_keyword="path",
    )

    GLib.timeout_add(10, io_readable)

    section("Ready")
    log(f"  Advertising as {alias}")
    log("  1. Pair/connect this device from the tablet Bluetooth settings.")
    log("  2. Keep typing here until you want the tablet.")
    log("  3. Press Ctrl+Alt+K to switch the keyboard to the tablet.")
    log("  4. Press Ctrl+Alt+K again to bring it back to the laptop.")
    log("  If the tablet was paired before this project changed the HID map,")
    log("  forget the old device on the tablet and pair again.")
    log("  Ctrl-C to stop.")
    _notify(
        "connect-tablet ready",
        "Laptop mode is on. Press Ctrl+Alt+K after the tablet connects.",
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
        if keyboard is not None:
            keyboard.close()
        lock.release()
        log("Stopped. Input is back on the laptop.")
    return 0

