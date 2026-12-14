#!/usr/bin/env bash
# Root-owned service pre-start helper. Never read commands from a web request.
set -euo pipefail
for cb_rc_path in /sys/class/rc/rc*; do
  [[ -d "$cb_rc_path" ]] || continue
  cb_driver="$(basename "$(readlink -f "$cb_rc_path/device/driver")")"
  [[ "${cb_driver//-/_}" == *gpio_ir* ]] || continue
  # Clear keyboard mappings, especially KEY_POWER, so IR never shuts down Linux.
  # The agent consumes protocol/scancode frames directly instead.
  /usr/bin/ir-keytable -s "$(basename "$cb_rc_path")" -c -p lirc -p nec -p rc-5 -p rc-6 -p jvc -p sony
done
