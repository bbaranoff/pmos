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
| `packaging/aports/c54x-tel` + `apps/c54x-tel` | the phone through the c54x node: c54x-tel (GTK4/libadwaita), c54x-modem (GNOME Calls) |
| `tools/rpi-install.sh` | brings a Pi already flashed to the level of the latest image (`wget -qO- ... \| sudo sh`) |

**The kernel.** Ours: `linux-postmarketos-stable` (7.0.12 on v26.06), the very package of the bench
phone. Its exact config is the one of the release `pmos-image` (osmo-build-pmos-kernel_v26.06_amd64.deb
-> apk -> `/boot/config`), x86_64: `osmo-pmos-kconfig.py` takes what it changes in pmaports'
`config-stable.x86_64` (the PPP block: `PPP`, `PPP_ASYNC`, `PPP_SYNC_TTY`, `PPP_DEFLATE`,
`PPP_BSDCOMP`, `PPP_FILTER`, `PPP_MULTILINK`, `SLHC`), puts it on `config-stable.aarch64` (which
already has the BCM2711 of the Pi 4: vc4/v3d, PCIe + VL805 xHCI, SDHCI, GENET), then the E3372h
options (`USB_WDM`, `USB_NET_HUAWEI_CDC_NCM`, `USB_NET_CDC_MBIM`, `USB_NET_QMI_WWAN`, with
`CDC_NCM`, `CDCETHER`, `USB_SERIAL_OPTION` already there). Report: `dist/rpi4-kernel-options.txt`.
pkgrel = the repository's + 100 (`OSMO_RPI_KREL`); the script checks that the apk built has
`ppp_async.ko`, `huawei_cdc_ncm.ko`, `ili9486.ko` and `ads7846.ko`.

**Flashing.**

    sha256sum -c rpi4-phosh.img.xz.sha256
    xzcat rpi4-phosh.img.xz | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress
    # or: sudo bmaptool copy rpi4-phosh.img.xz /dev/sdX

First boot: the root partition grows to the whole card; the Phosh session of `user` opens by itself
(autologin: phrog's PIN keypad did not take mouse clicks on the real Pi; `osmo-rpi4-autologin off`
for the PIN screen). No PIN to unlock either (`sm.puri.phosh.lockscreen require-unlock=false`,
screensaver lock off): Phosh starts locked, swipe up. Text at 0.8 (`text-scaling-factor`) for the
TFT. Change the PIN with `passwd` all the same: it guards `sudo` and SSH. User `user`, PIN **147147** (the bench's
default, `OSMO_PMOS_PASSWORD`; change it with `passwd`). Serial console on GPIO 14/15
(115200, `ttyS1`); local firmware settings in `/boot/usercfg.txt`.

**The stick.** It arrives as a CD-ROM (12d1:1f01); `osmo-e3372h` switches it (`usb_modeswitch -J`):
- *stick* firmware (E3372h-153, 12d1:1506): AT ports (`option`) + NCM (`huawei_cdc_ncm`) ->
  ModemManager (plugin huawei): **SMS** (Chatty) and **data** (Settings > Mobile network, APN);
- *HiLink* firmware (E3372h-320/607, 12d1:14dc): a network card (`cdc_ether`, the stick routes,
  192.168.8.1) -> NetworkManager, **data only**; its SMS stay behind its web interface.

**The 3.5" SPI TFT.** Waveshare 3.5" (LCD35 / MPI3501: ILI9486 320x480 + XPT2046 touch) plugged
on the GPIO header: the kernel has the mainline drivers (`TINYDRM_ILI9486`, `TOUCHSCREEN_ADS7846`,
`configs/pmos/rpi4-kernel-tft35.config`), `device-osmo-rpi4` the overlay
(`c54x-tft35.dts` -> `/boot/overlays/c54x-tft35.dtbo`, `dtoverlay=c54x-tft35` in `config.txt`: SPI0,
LCD on CE0 + D/C GPIO24 + reset GPIO25, touch on CE1 + PENIRQ GPIO17, chip selects as GPIOs: without
them the BCM2711 SPI creates no device). The panel is natively 480x320: Phosh is upright and whole on
it with `[output:SPI-1]` `rotate = 90`, `scale = 1` (a fractional scale loses the mouse clicks; smaller text: `text-scaling-factor`) (`/etc/phosh/phoc.ini` and `/etc/phrog/phoc.ini`
for the greeter; the key is `rotate`, `transform` is ignored). phoc crashes with HDMI and the TFT
together, so with the TFT the HDMI outputs are off on the kernel command line
(`video=HDMI-A-1:d video=HDMI-A-2:d` in `/boot/cmdline.txt`). `osmo-rpi4-ecran tft` (the image's
default) / `osmo-rpi4-ecran hdmi` switches both (overlay + command line), at the next boot. Checked
on the real Pi (picture upright and whole). The touch does NOT work yet (one interrupt on GPIO17, then
nothing; it also took the clicks of a USB mouse): `ads7846` is blacklisted
(`/etc/modprobe.d/c54x-sans-tactile.conf`), `sudo modprobe ads7846` to try it.

**Voice: no, through the stick.** The E3372h has no voice path (no PCM/USB audio, voice disabled in
the firmware): it keeps data and the operator's SMS (ModemManager, Chatty).

**The phone goes through the c54x node.** ONE choice for the whole phone, on the first launch of
« Téléphone c54x » (c54x-tel): **c54x.org** (default) or **the address of one's own node** (IP or
name, port, http or https: `192.168.1.20:8080`, `http://10.99.0.1:8089`, `https://node/web/`),
changeable in its menu « Nœud… », preset by `rpi-install.sh --noeud` (`/etc/c54x/noeud`; the choice
made in the app is `~/.config/c54x-tel/noeud.json`). The way is the HTTP(S) API of the web console
(`<node>/web/api/` or `<node>/api/`: `ms`, `appel`, `sms`, `son-ws`), **no SIP**:
- **GNOME Calls** (the Téléphone app, first in the dock) calls through **c54x-modem**: a « modem »
  speaking the part of oFono's D-Bus API Calls uses (`org.ofono` on the system bus, oFono itself
  is not installed; `org.c54x.Modem.conf` lets the session user own the name; Calls loads its
  `ofono` plugin, `91_c54x-tel.gschema.override`). Dial / answer / hang up -> `api/appel`; call
  state <- `api/sms` (`appel`, the call control state of the mobile); caller <- `api/mobile-vty`;
  sound <-> `api/son-ws` (one WebSocket, s16le 8 kHz) <-> pacat as a phone stream (callaudiod,
  Calls' mute act on it). Calls shows the modem « node · number » while the user is signed in and
  his mobile runs. No DTMF (the API has none).
- **SMS of the node**: c54x-tel (conversations, `sms:` links via `/etc/xdg/phosh-mimeapps.list`);
  c54x-modem announces the received ones as notifications. Chatty stays on the stick's SMS:
  its SMS backend is ModemManager only, and a fake ModemManager would take the bus name the
  stick needs.
- **c54x-tel** is the sign-in (c54x.org: e-mail/password, Google/GitHub with PKCE back through
  `c54x://`, the console's QR link; a node made like c54x.org: the same at `<node>/web/_auth/`;
  a node without it: login/password of its reverse proxy as HTTP Basic, or nothing on a LAN),
  « Lancer mon mobile », the SMS. Sessions per node in `~/.config/c54x-tel/session.json` (0600),
  nothing baked in.

**A Pi already flashed.** Everything above without re-flashing, on the Pi:

    wget -qO- https://raw.githubusercontent.com/bbaranoff/pmos/main/tools/rpi-install.sh | sudo sh
    wget -qO- https://raw.githubusercontent.com/bbaranoff/pmos/main/tools/rpi-install.sh | sudo sh -s -- --noeud http://IP:PORT
    wget -qO- https://raw.githubusercontent.com/bbaranoff/pmos/main/tools/rpi-install.sh | sudo sh -s -- --hdmi
    wget -qO- https://raw.githubusercontent.com/bbaranoff/pmos/main/tools/rpi-install.sh | sudo sh -s -- --sans-autologin

(the image has busybox's wget, not curl.) 
It fetches `rpi4-apks.tar` (+ `.sha256`) from the `pmos-image` release (made by `osmo-pmos-rpi`:
our kernel, device-osmo-rpi4, osmo-e3372h, c54x-site, c54x-tel and the public key they are signed
with), checks it, `apk add --upgrade`, refreshes `/boot`, enables the TFT overlay and asks for a
reboot. Our kernel carries `pkgrel` r100+ (the repository's + 100) so that apk takes it over the
mirror's build of the same version.

Packages of the image: `RPI_EXTRA` in `tools/osmo-pmos-rpi.sh`, `OSMO_RPI_EXTRA=a,b` to add.
