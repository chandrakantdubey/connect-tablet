#!/usr/bin/env bash
# Install connect-tablet for the current desktop user.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
USER_NAME="${SUDO_USER:-$USER}"

if [[ "${EUID}" -ne 0 ]]; then
  echo "Re-running with sudo..."
  exec sudo --preserve-env=USER "$0" "$@"
fi

echo "Installing system packages..."
if command -v dnf >/dev/null 2>&1; then
  dnf install -y python3-dbus python3-gobject bluez
elif command -v apt-get >/dev/null 2>&1; then
  apt-get update
  apt-get install -y python3-dbus python3-gi bluez
else
  echo "Install python3-dbus, PyGObject, and BlueZ with your package manager."
fi

echo "Installing udev rules..."
install -m 0644 "$ROOT/udev/99-connect-tablet.rules" /etc/udev/rules.d/99-connect-tablet.rules
udevadm control --reload-rules
udevadm trigger --subsystem-match=input --action=change

echo "Adding ${USER_NAME} to the input group..."
usermod -aG input "$USER_NAME"

echo "Installing Python package..."
python3 -m pip install --upgrade "$ROOT"

echo
echo "Install complete."
echo "Log out and back in so the input-group membership applies."
echo "Then run:"
echo "  connect-tablet --check"
echo "  connect-tablet --mode keyboard"
