#!/bin/bash
# osmo-pmos-opi5max.sh - THE BENCH PHONE AND ITS GSM NODE ON AN ORANGE PI 5 MAX
# (RK3588: 4x Cortex-A76 + 4x Cortex-A55): osmo-pmos-rpi with
# OSMO_PMOS_CARTE=opi5max. Same options, same packages, same kernel apk and
# same work directory as the Raspberry Pi 4 (nothing is duplicated); the board
# brings its device (packaging/aports/device-osmo-opi5max) and its U-Boot
# (packaging/aports/u-boot-osmo-opi5max). Result: dist/opi5max-phosh.img.xz.
#
#   osmo-pmos-opi5max [--init|--rebuild|--no-install|--sans-noeud]
#   OSMO_RPI_VERSION=rc0 osmo-pmos-opi5max     -> opi5max-phosh-rc0.img.xz
exec env OSMO_PMOS_CARTE=opi5max "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/osmo-pmos-rpi.sh" "$@"
