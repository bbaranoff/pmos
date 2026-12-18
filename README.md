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

## Launchers

The package `osmo-banc-pmos` installs into `/usr/share/applications`, from `data/desktop/`:

| launcher | runs |
|---|---|
| `osmo-pmos.desktop` (« Le telephone du banc », in the dock) | `osmo-gtk-run ... -- osmo-pmos up`; actions status, stop, build |
| `osmo-pmos-smartphone.desktop` | `osmo-gtk-run ... -- env OSMO_PMOS_RES=720x1440 osmo-pmos-qemu`; stop, setup, VM without modem |
| `osmo-pmos-tablette.desktop` | the same at 1280x800 |

`osmo-pmos*` are this package's commands (`debian/links`, `/usr/bin`), `osmo-gtk-run` comes with `osmo-gtk`
(`Recommends`; `TryExec=osmo-gtk-run`). Icons: `phone`, `tablet` of the icon theme, as in osmo-operator.
`osmo-pmos-install --launchers` writes the same three files only when no package owns them (a git clone).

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

## The Raspberry Pi 4 phone (`osmo-pmos-rpi`)

The same postmarketOS, on real hardware: a Raspberry Pi 4 boots pmOS straight from the SD card,
Phosh on HDMI (touch screen or mouse), a Huawei E3372h USB stick as its modem, and c54x.org with
its telephone in the dock.

    osmo-pmos-rpi                 # pmaports v26.06 + our kernel + our packages + the image
    osmo-pmos-rpi --init          # prepare only (pmbootstrap, pmaports, kernel config, aports)
    osmo-pmos-rpi --rebuild       # recompile the kernel even if its apk is there

Result: `dist/rpi4-phosh.img.xz` and `dist/rpi4-phosh.img.xz.sha256` (the work directory is
`~/.local/var/pmbootstrap-rpi4`, the config `~/.config/pmbootstrap_v3-rpi4.cfg`: the QEMU bench's
config and work directory are not touched). Also in the `pmos-image` release of
bbaranoff/osmo-operator, as `rpi4-phosh.img.xz`.

| file | what |
|---|---|
| `tools/osmo-pmos-rpi.sh` | the command (pmbootstrap 3.12.1, cross-built through qemu-user, root accepted) |
| `tools/osmo-pmos-kconfig.py` | our kernel config moved onto aarch64 (see below) |
| `configs/pmos/pmbootstrap_rpi4.cfg` | the pmbootstrap template (device `osmo-rpi4`, `ui = phosh`, fr_FR) |
| `configs/pmos/rpi4-kernel-e3372h.config` | the kernel options of the E3372h |
| `packaging/aports/device-osmo-rpi4` | the device: Pi firmware -> `/boot/vmlinuz` + `/boot/initramfs` + dtb, no U-Boot, MBR + FAT32 |
| `packaging/aports/osmo-e3372h` | usb_modeswitch rule, modules, ModemManager / NetworkManager |
| `packaging/aports/c54x-site` | c54x.org launcher, Phosh favourites (`90_c54x.gschema.override`) |
| `packaging/aports/c54x-tel` + `apps/c54x-tel` | the telephone of c54x.org (GTK4/libadwaita) |

**The kernel.** Ours: `linux-postmarketos-stable` (7.0.12 on v26.06), the very package of the bench
phone. Its exact config is the one of the release `pmos-image` (osmo-build-pmos-kernel_v26.06_amd64.deb
-> apk -> `/boot/config`), x86_64: `osmo-pmos-kconfig.py` takes what it changes in pmaports'
`config-stable.x86_64` (the PPP block: `PPP`, `PPP_ASYNC`, `PPP_SYNC_TTY`, `PPP_DEFLATE`,
`PPP_BSDCOMP`, `PPP_FILTER`, `PPP_MULTILINK`, `SLHC`), puts it on `config-stable.aarch64` (which
already has the BCM2711 of the Pi 4: vc4/v3d, PCIe + VL805 xHCI, SDHCI, GENET), then the E3372h
options (`USB_WDM`, `USB_NET_HUAWEI_CDC_NCM`, `USB_NET_CDC_MBIM`, `USB_NET_QMI_WWAN`, with
`CDC_NCM`, `CDCETHER`, `USB_SERIAL_OPTION` already there). Report: `dist/rpi4-kernel-options.txt`.
Same pkgver/pkgrel as the repository: the script checks that the apk built has `ppp_async.ko`
and `huawei_cdc_ncm.ko`.

**Flashing.**

    sha256sum -c rpi4-phosh.img.xz.sha256
    xzcat rpi4-phosh.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
    # or: sudo bmaptool copy rpi4-phosh.img.xz /dev/sdX

First boot: the root partition grows to the whole card. User `user`, PIN **147147** (the bench's
default, `OSMO_PMOS_PASSWORD`; change it with `passwd`). Serial console on GPIO 14/15
(115200, `ttyS1`); local firmware settings in `/boot/usercfg.txt`.

**The stick.** It arrives as a CD-ROM (12d1:1f01); `osmo-e3372h` switches it (`usb_modeswitch -J`):
- *stick* firmware (E3372h-153, 12d1:1506): AT ports (`option`) + NCM (`huawei_cdc_ncm`) ->
  ModemManager (plugin huawei): **SMS** (Chatty) and **data** (Settings > Mobile network, APN);
- *HiLink* firmware (E3372h-320/607, 12d1:14dc): a network card (`cdc_ether`, the stick routes,
  192.168.8.1) -> NetworkManager, **data only**; its SMS stay behind its web interface.

**Voice: no.** The E3372h has no voice path (no PCM/USB audio, voice disabled in the firmware):
GNOME Calls will not make GSM calls through it. Calls go through **c54x-tel** (the phone of
c54x.org: the emulated mobile of the bench, its sound over HTTPS, played and recorded with
pacat), data and SMS through
the stick.

**c54x-tel.** The first screen of the Android app (0.21+), native: sign in (e-mail/password,
Google/GitHub in the browser with PKCE back through `c54x://`, or the console's link), then
« Lancer mon mobile », keypad and calls (`api/appel`, sound `api/son`), SMS conversations
(`api/sms`). Nothing is baked in: the session (12 h) lives in `~/.config/c54x-tel/session.json`
(0600). Packages of the image: `RPI_EXTRA` in `tools/osmo-pmos-rpi.sh`, `OSMO_RPI_EXTRA=a,b` to add.
