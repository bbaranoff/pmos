# pmos

The bench phone: postmarketOS (Phosh) in QEMU, plugged on the bench modem
(osmo-phonesim-banc.py over a PCI serial port, the voice through PulseAudio).
Taken out of osmo-operator on 2026-12-06 (see `HISTORY-osmo-operator.txt`).

| file | what |
|---|---|
| `tools/osmo-pmos.sh` | the command: `osmo-pmos up | install | start | stop | status | shell | mm | at | log` |
| `tools/osmo-pmos-install.sh` | pmbootstrap, the PPP kernel, the image, the launchers (also sourced by addition.sh, update.sh, the ISO) |
| `tools/osmo-pmos-build.sh` | builds the image (`pmbootstrap install`) |
| `tools/osmo-pmos-qemu.sh` | the VM (`smartphone` or `tablette` format) |
| `tools/osmo-pmos-setup.sh` | the modem and the voice of a running VM |
| `configs/pmos/pmbootstrap_v3.cfg` | the pmbootstrap configuration |
| `patches/` | pmbootstrap (bench QEMU), pmaports (PPP kernel), linux (objtool) |
| `packaging/build-pmos-kernel-deb.sh` | the PPP kernel as a .deb |
| `.github/workflows/build-pmos-image.yml` | the image built on GitHub (release `pmos-image`) |

## Commands

    make install        # BINDIR=/usr/local/bin by default

`osmo-pmos`, `osmo-pmos-build`, `osmo-pmos-install`, `osmo-pmos-qemu`, `osmo-pmos-setup`.
`osmo-pmos` prints its role in yellow at start.

## Neighbours

`osmo-operator` (`OSMO_OPERATOR_ROOT`, or `OSMO_REPO`): `tools/osmo-phonesim-banc.py` (the modem),
`tools/at-cmd.py`, `tools/osmo-gtk-run.py` (the launch windows);
`operator` (`OPERATOR_ROOT`): `lib/audio.sh`. Default: `/opt/GSM/<name>`.

The image and the kernel are still downloaded from the `pmos-image` release of
bbaranoff/osmo-operator (`OSMO_PMOS_IMAGE_URL`, `OSMO_PMOS_KERNEL_URL`).
