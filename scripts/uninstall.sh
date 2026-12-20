#!/usr/bin/env bash
set -euo pipefail

if [[ "${EUID}" -ne 0 ]]; then
  exec sudo "$0" "$@"
fi

rm -f /etc/udev/rules.d/99-connect-tablet.rules
udevadm control --reload-rules
python3 -m pip uninstall -y connect-tablet || true
echo "Removed udev rule and Python package. The input-group membership was left unchanged."
