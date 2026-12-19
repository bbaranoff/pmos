#!/bin/bash
# =============================================================================
# osmo-pmos-rpi.sh - THE BENCH PHONE ON A RASPBERRY PI 4: postmarketOS booted
# straight from the SD card, Phosh, a Huawei E3372h USB stick as the modem,
# c54x.org and its telephone (c54x-tel) in the dock.
#
# WHAT IS BUILT (pmbootstrap, cross-built on an x86_64 host through qemu-user):
#   device   osmo-rpi4 (packaging/aports/device-osmo-rpi4): the Pi firmware
#            (raspberrypi-bootloader) loads /boot/vmlinuz, /boot/initramfs and
#            the mainline dtb itself - no U-Boot. MBR, FAT32 boot partition.
#   kernel   OUR kernel: linux-postmarketos-stable of the same pmaports, its
#            config-stable.aarch64 + what the config of the GitHub release
#            « pmos-image » of bbaranoff/osmo-operator (the bench phone's kernel,
#            x86_64) changes in config-stable.x86_64 (PPP...) + the E3372h
#            options (configs/pmos/rpi4-kernel-e3372h.config) + the 3.5" SPI TFT
#            (configs/pmos/rpi4-kernel-tft35.config: ILI9486, ADS7846), merged by
#            tools/osmo-pmos-kconfig.py. Same pkgver/pkgrel as the repository:
#            the local apk is checked for ppp_async.ko / huawei_cdc_ncm.ko.
#   packages osmo-e3372h (usb_modeswitch rule, modules, ModemManager),
#            c54x-site (c54x.org launcher, Phosh favourites), c54x-tel (the
#            phone and SMS of c54x.org, apps/c54x-tel) - packaging/aports.
#   node     (v2) c54x-noeud-pi: the Pi carries its own GSM node, the bench
#            of the Debian package operator-dsp ported to apk (Osmocom from
#            its releases, OsmocomBB, qosmo, c54x-exe, the osmo-banc-* trees,
#            osmo-all, osmo-web on 127.0.0.1:8080 for c54x-tel). The kernel
#            gets SCTP (configs/pmos/rpi4-kernel-gsm.config) for M3UA.
#   image    dist/rpi4-phosh.img.xz (+ .sha256), to write with dd or bmaptool.
#
#   osmo-pmos-rpi                 everything (kernel only rebuilt if needed)
#   osmo-pmos-rpi --init          pmbootstrap, pmaports, kernel config, aports: no build
#   osmo-pmos-rpi --rebuild       recompile the kernel even if the apk is there
#   osmo-pmos-rpi --no-install    the packages only, no image
#   osmo-pmos-rpi --sans-noeud    without the GSM node (default on rpi4: the Pi 4 does not hold a call
#                                 on its own emulated bench; its modem AT, c54x-modem-banc, plays the
#                                 bench of a PC brought by the PC's tunnel, Debian package c54x-pi-banc)
#   osmo-pmos-rpi --avec-noeud    with the GSM node (c54x-noeud-pi; default on opi5max)
#   JOBS=4 osmo-pmos-rpi          fewer cores
# Environment: OSMO_PMOS_BRANCH (v26.06), OSMO_PMB_WORK (~/.local/var/pmbootstrap-rpi4),
# OSMO_RPI_OUT (<repo>/dist), OSMO_RPI_EXTRA (more packages, comma-separated),
# OSMO_PMOS_PASSWORD (147147, the bench's default PIN: change it with passwd),
# OSMO_RPI_VERSION (a name for the release: rc0 -> rpi4-phosh-rc0.img.xz, rpi4-apks-rc0.tar).
#
# THE BOARD: OSMO_PMOS_CARTE=rpi4 (default) | opi5max (osmo-pmos-opi5max).
#   opi5max  Orange Pi 5 Max (RK3588): device osmo-opi5max + u-boot-osmo-opi5max
#            (U-Boot mainline at 32 KiB of the SD card, extlinux), GPT, HDMI.
#            The SAME kernel apk (its config already has ARCH_ROCKCHIP and the
#            dtb rk3588-orangepi-5-max) and the SAME node packages: the work
#            directory is shared, nothing is rebuilt that the Pi 4 has built.
#            -> dist/opi5max-phosh.img.xz, dist/opi5max-apks.tar
#
# Root accepted (pmbootstrap --as-root); under a regular account pmbootstrap
# asks for sudo itself. Does not touch the QEMU bench (its own config
# ~/.config/pmbootstrap_v3.cfg and work directory are left alone).
# =============================================================================
set -u

REPO="${PMOS_ROOT:-"$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")/.." && pwd)"}"
UI="${OSMO_UI_ROOT:-/opt/user_interface}"
PM="$UI/pmos"
KD="$UI/kernel/pmos"
PMOS_BRANCH="${OSMO_PMOS_BRANCH:-v26.06}"
PMAPORTS_GIT=https://gitlab.postmarketos.org/postmarketOS/pmaports.git
PMB_GIT="${OSMO_PMB_GIT:-https://gitlab.postmarketos.org/postmarketOS/pmbootstrap.git}"
PMB_REF="${OSMO_PMB_REF:-3.12.1}"      # same pin as osmo-pmos-install (3.13 = « Nura », other remote)
KERNEL_URL="${OSMO_PMOS_KERNEL_URL:-https://github.com/bbaranoff/osmo-operator/releases/download/pmos-image/osmo-build-pmos-kernel_${PMOS_BRANCH}_amd64.deb}"
CARTE="${OSMO_PMOS_CARTE:-rpi4}"
case "$CARTE" in
    rpi4)    DEVICE=osmo-rpi4;    DEVPKGS="device-osmo-rpi4"; KDTB=broadcom/bcm2711-rpi-4-b.dtb
             TITRE="Raspberry Pi 4" ;;
    opi5max) DEVICE=osmo-opi5max; DEVPKGS="u-boot-osmo-opi5max device-osmo-opi5max"
             KDTB=rockchip/rk3588-orangepi-5-max.dtb; TITRE="Orange Pi 5 Max" ;;
    *) echo "OSMO_PMOS_CARTE=$CARTE : rpi4 ou opi5max" >&2; exit 2 ;;
esac
CFG="$HOME/.config/pmbootstrap_v3-$CARTE.cfg"
WORK="${OSMO_PMB_WORK:-}"
[ -z "$WORK" ] && [ -f "$CFG" ] && WORK="$(sed -n 's/^work *= *//p' "$CFG" | head -1)"
[ -z "$WORK" ] && WORK="$HOME/.local/var/pmbootstrap-rpi4"
PMAPORTS="$WORK/cache_git/pmaports"
KDIR="$PMAPORTS/device/main/linux-postmarketos-stable"
KCFG="$KDIR/config-stable.aarch64"
OUT="${OSMO_RPI_OUT:-$REPO/dist}"
# installed from the .deb (/opt/GSM/pmos, root's): the image goes to the account
{ mkdir -p "$OUT" 2>/dev/null && [ -w "$OUT" ]; } || OUT="$HOME/osmo-pmos-rpi"
JOBS="${JOBS:-$(nproc)}"
PASS="${OSMO_PMOS_PASSWORD:-147147}"
SUF="${OSMO_RPI_VERSION:+-$OSMO_RPI_VERSION}"
IMG_XZ="$CARTE-phosh$SUF.img.xz"; APKS_TAR="$CARTE-apks$SUF.tar"
# THE PACKAGES OF THE IMAGE, on top of Phosh and its extras. One list, easy to
# extend (OSMO_RPI_EXTRA=foo,bar). Ours come from packaging/aports (OURS).
OURS="osmo-e3372h c54x-site c54x-tel c54x-modem-banc $DEVPKGS network-monitor"
# THE PI'S OWN GSM NODE (v2, c54x-noeud-pi): the bench of operator-dsp ported
# to apk (packaging/aports), in build order. Built only when their apk is
# missing or older (no --force: qosmo alone is long). --sans-noeud: without.
BANC="libosmocore libosmo-netif libsmpp34 libosmo-sigtran libosmo-abis osmo-hlr osmo-mgw
 osmo-msc osmo-bsc osmo-bts osmo-sip-connector libosmo-gprs osmo-gapk osmocom-bb-host
 c54x-exe qosmo osmo-banc-pbx osmo-banc-operator osmo-banc-interface osmo-gtk osmo-all c54x-noeud-pi"
RPI_EXTRA="device-$DEVICE-nonfree-firmware,osmo-e3372h,c54x-site,c54x-tel,c54x-modem-banc,network-monitor,pulseaudio-utils,modemmanager,usb-modeswitch,ppp,networkmanager-wwan,networkmanager-ppp,alsa-utils,socat,picocom,minicom,openssh-server"
INSTALL=1; REBUILD=0; INIT_ONLY=0; NOEUD=1
# [2026-12-19] the Pi 4 does not hold a call on its own bench (the emulated radio saturates its 4 cores)
[ "$CARTE" = rpi4 ] && NOEUD=0
for a in "$@"; do
    case "$a" in
        --sans-noeud) NOEUD=0 ;;
        --avec-noeud) NOEUD=1 ;;
        --no-install) INSTALL=0 ;;
        --rebuild)    REBUILD=1 ;;
        --init)       INIT_ONLY=1 ;;
        -h|--help)    sed -n '2,55p' "$0"; exit 0 ;;
        *) echo "argument inconnu : $a (--init|--rebuild|--no-install|--sans-noeud|--avec-noeud)" >&2; exit 2 ;;
    esac
done
[ "$NOEUD" = 1 ] || BANC=""
[ -n "$BANC" ] && RPI_EXTRA="$RPI_EXTRA,c54x-noeud-pi"
[ -n "${OSMO_RPI_EXTRA:-}" ] && RPI_EXTRA="$RPI_EXTRA,$OSMO_RPI_EXTRA"

RED='\033[0;31m'; GREEN='\033[0;32m'; YELLOW='\033[1;33m'; CYAN='\033[0;36m'; NC='\033[0m'
say()  { echo -e "${CYAN}→${NC} $*"; }
ok()   { echo -e "${GREEN}✓${NC} $*"; }
warn() { echo -e "${YELLOW}!${NC} $*"; }
die()  { echo -e "${RED}✗${NC} $*" >&2; exit 1; }
echo -e "${YELLOW}osmo-pmos-rpi : le telephone du banc sur $TITRE (postmarketOS $PMOS_BRANCH, Phosh, cle E3372h)${NC}"

# ── pmbootstrap: the bench's one, else a clone of the pinned release ────────
PMB="${PMB:-}"
for _p in "$PMB" "$PM/pmbootstrap/pmbootstrap.py" "$(command -v pmbootstrap 2>/dev/null)" "$HOME/.cache/osmo-pmos/pmbootstrap/pmbootstrap.py"; do
    [ -n "$_p" ] && [ -x "$_p" ] && { PMB="$_p"; break; }
done
if [ -z "$PMB" ] || [ ! -x "$PMB" ]; then
    say "pmbootstrap $PMB_REF : clone dans ~/.cache/osmo-pmos/pmbootstrap"
    mkdir -p "$HOME/.cache/osmo-pmos"
    git clone -q --depth 1 --branch "$PMB_REF" "$PMB_GIT" "$HOME/.cache/osmo-pmos/pmbootstrap" \
        || die "clone de pmbootstrap impossible (reseau ?)"
    PMB="$HOME/.cache/osmo-pmos/pmbootstrap/pmbootstrap.py"
fi
# The bench patch (patches/pmbootstrap-osmo-bench-qemu.patch) also matters
# here: on the bench 127.0.0.1:5038 is Asterisk's AMI, and an unpatched
# pmbootstrap aborts every build trying to « adb kill-server » it.
_pd="$(dirname "$PMB")"
if [ -d "$_pd/.git" ] && ! grep -q 'osmo-operator: on this bench' "$_pd/pmb/chroot/shutdown.py" 2>/dev/null \
   && git -C "$_pd" apply --check "$REPO/patches/pmbootstrap-osmo-bench-qemu.patch" 2>/dev/null; then
    git -C "$_pd" apply "$REPO/patches/pmbootstrap-osmo-bench-qemu.patch" && ok "pmbootstrap : patch du banc applique"
fi
PMB_OPTS=(); [ "$(id -u)" -eq 0 ] && PMB_OPTS=(--as-root)
PMB_OPTS+=(-c "$CFG")
pmb() { "$PMB" "${PMB_OPTS[@]}" "$@"; }
ok "pmbootstrap : $PMB"

# ── the config of this target ───────────────────────────────────────────────
_tpl="$REPO/configs/pmos/pmbootstrap_$CARTE.cfg"; [ -f "$_tpl" ] || _tpl="$PM/pmbootstrap_$CARTE.cfg"
[ -f "$_tpl" ] || die "gabarit pmbootstrap_$CARTE.cfg introuvable"
mkdir -p "$(dirname "$CFG")" "$WORK" "$OUT"
sed "s#@WORK@#$WORK#g; s#@APORTS@#$PMAPORTS#g; s#@EXTRA@#$RPI_EXTRA#g" "$_tpl" > "$CFG"
ok "config : $CFG (device $DEVICE, ui phosh, work $WORK)"
if [ ! -f "$WORK/version" ]; then
    _wv="$(grep -m1 -oE '^work_version *= *[0-9]+' "$(dirname "$PMB")/pmb/config/__init__.py" 2>/dev/null | grep -oE '[0-9]+$')"
    echo "${_wv:-8}" > "$WORK/version"
fi
exec 9>"$WORK/.osmo-pmos-rpi.lock"
flock -n 9 || die "un autre osmo-pmos-rpi tourne deja ($WORK)"

# ── pmaports: the head of the release branch, --depth 1 ─────────────────────
if [ -d "$PMAPORTS/.git" ] && ! git -C "$PMAPORTS" rev-parse --verify HEAD >/dev/null 2>&1; then
    warn "pmaports : clone interrompu, on le refait"; rm -rf "$PMAPORTS"
fi
if [ ! -d "$PMAPORTS/.git" ]; then
    say "pmaports : la tete de $PMOS_BRANCH (fetch --depth 1)..."
    mkdir -p "$PMAPORTS"
    ( cd "$PMAPORTS" && git init -q && git remote add origin "$PMAPORTS_GIT" \
      && git fetch -q --depth 1 origin "refs/heads/$PMOS_BRANCH" && git checkout -q -B "$PMOS_BRANCH" FETCH_HEAD \
      && git update-ref "refs/remotes/origin/$PMOS_BRANCH" FETCH_HEAD \
      && git fetch -q --depth 1 origin refs/heads/main && git update-ref refs/remotes/origin/main FETCH_HEAD ) \
      || { rm -rf "$PMAPORTS"; die "pmaports : fetch de $PMOS_BRANCH impossible (reseau ?)"; }
fi
ok "pmaports $PMOS_BRANCH au commit $(git -C "$PMAPORTS" rev-parse --short HEAD)"

# ── OUR kernel config: the release's options on config-stable.aarch64 ──────
# The release config: the apk of the osmo-build-pmos-kernel .deb when it is
# installed for this branch, else the .deb of the release, downloaded.
REL="$WORK/osmo-release"; mkdir -p "$REL"
_apk=""
if [ -f "$KD/apk.info" ] && [ "$(cut -d' ' -f1 < "$KD/apk.info")" = "$PMOS_BRANCH" ]; then
    _apk="$(ls "$KD"/linux-postmarketos-stable-*.apk 2>/dev/null | head -1)"
fi
if [ -z "$_apk" ]; then
    _deb="$REL/$(basename "$KERNEL_URL")"
    if [ ! -s "$_deb" ]; then
        say "noyau du release : $KERNEL_URL"
        curl -fL --retry 3 -o "$_deb.part" "$KERNEL_URL" && mv -f "$_deb.part" "$_deb" \
            || die "telechargement du noyau du release impossible ($KERNEL_URL)"
    fi
    rm -rf "$REL/deb"; mkdir -p "$REL/deb"
    dpkg-deb -x "$_deb" "$REL/deb" 2>/dev/null || ( cd "$REL/deb" && ar p "$_deb" data.tar.xz | tar xJ ) \
        || die "extraction de $_deb"
    _apk="$(find "$REL/deb" -name 'linux-postmarketos-stable-*.apk' | head -1)"
fi
[ -n "$_apk" ] || die "pas d apk du noyau dans le release"
tar xzf "$_apk" -C "$REL" boot/config 2>/dev/null; RCFG="$REL/boot/config"
[ -s "$RCFG" ] || die "pas de /boot/config dans $_apk"
_rver="$(sed -n 's/^# Linux\/[a-z0-9_]* \([0-9.]*\) Kernel Configuration/\1/p' "$RCFG" | head -1)"
_pver="$(sed -n 's/^pkgver=//p' "$KDIR/APKBUILD")"
ok "config du release : $(basename "$_apk") (noyau $_rver ; pmaports : $_pver)"
[ "$_rver" = "$_pver" ] || warn "le noyau du release ($_rver) n est pas celui de pmaports ($_pver) : ses options sont reportees quand meme"
git -C "$PMAPORTS" checkout -q -- device/main/linux-postmarketos-stable
python3 "$REPO/tools/osmo-pmos-kconfig.py" "$RCFG" "$KDIR/config-stable.x86_64" "$KCFG" \
    "$REPO/configs/pmos/rpi4-kernel-e3372h.config" "$REPO/configs/pmos/rpi4-kernel-tft35.config" \
    "$REPO/configs/pmos/rpi4-kernel-gsm.config" \
    2> "$OUT/rpi4-kernel-options.txt" \
    || die "fusion de la config impossible"
sed 's/^/    /' "$OUT/rpi4-kernel-options.txt"
somme="$(sha512sum "$KCFG" | cut -d' ' -f1)"
sed -i "s/^[0-9a-f]\{128\}  config-stable.aarch64\$/$somme  config-stable.aarch64/" "$KDIR/APKBUILD"
grep -q "^$somme  config-stable.aarch64\$" "$KDIR/APKBUILD" || die "sha512 de config-stable.aarch64 non mis a jour"
ok "config-stable.aarch64 : options du release + E3372h + TFT + SCTP + RFCOMM (rapport : $OUT/rpi4-kernel-options.txt)"
# OUR kernel gets its own release number (r100 + the repository's), so that apk
# tells it from the repository's build of the same version: a Pi installed
# with an older image upgrades to it (tools/rpi-install.sh), and the mirror's
# r0 never replaces it.
KREL="${OSMO_RPI_KREL:-100}"
_rrel="$(sed -n 's/^pkgrel=//p' "$KDIR/APKBUILD")"
sed -i "s/^pkgrel=.*/pkgrel=$((KREL + _rrel))/" "$KDIR/APKBUILD"
ok "noyau : linux-postmarketos-stable-$(sed -n 's/^pkgver=//p' "$KDIR/APKBUILD")-r$((KREL + _rrel)) (le notre)"

# ── our packages into pmaports ──────────────────────────────────────────────
# network-monitor (the cellular monitor of the bench phone, as in the VM) is
# built from its own repository: OSMO_NETMON_SRC, else the checkout next to
# this one (../../network_monitoring), else a clone from GitHub. Version =
# VERSION of network-monitor.py (as its build-apk.sh does).
NETMON="${OSMO_NETMON_SRC:-$REPO/../../network_monitoring}"
if [ ! -f "$NETMON/apk/APKBUILD" ]; then
    NETMON="$WORK/network_monitoring"
    if [ -d "$NETMON/.git" ]; then git -C "$NETMON" pull -q --ff-only || warn "network_monitoring : pull impossible"
    else git clone -q --depth 1 https://github.com/bbaranoff/network_monitoring "$NETMON" || die "clone de network_monitoring"; fi
fi
for p in $OURS $BANC; do
    if [ "$p" = network-monitor ]; then
        dst="$PMAPORTS/osmo/$p"; rm -rf "$dst"; mkdir -p "$dst"
        cp "$NETMON/apk/APKBUILD" "$NETMON/network-monitor.py" "$NETMON/org.osmocom.NetworkMonitor.desktop" \
           "$NETMON/org.osmocom.NetworkMonitor.svg" "$NETMON/fonds/clair.jpg" "$NETMON/fonds/sombre.jpg" "$dst/" \
            || die "sources de network-monitor ($NETMON)"
        _nv="$(sed -n 's/^VERSION = "\(.*\)"/\1/p' "$dst/network-monitor.py")"
        [ -n "$_nv" ] && sed -i "s/^pkgver=.*/pkgver=$_nv/" "$dst/APKBUILD"
        continue
    fi
    src="$REPO/packaging/aports/$p"; [ -d "$src" ] || die "paquet $p absent ($src)"
    # a device must sit in a known category of pmaports (main, community,
    # testing...): « testing », as the Pi devices were
    case "$p" in device-*) dst="$PMAPORTS/device/testing/$p" ;; *) dst="$PMAPORTS/osmo/$p" ;; esac
    # -L: device-osmo-opi5max links the files it shares with device-osmo-rpi4
    rm -rf "$dst"; mkdir -p "$dst"; cp -aL "$src/." "$dst/"
    [ -d "$REPO/apps/$p" ] && cp -a "$REPO/apps/$p/." "$dst/"
done
ok "paquets du depot dans pmaports : $OURS${BANC:+ + le noeud GSM (c54x-noeud-pi)}"
for p in $OURS $BANC; do pmb -q checksum "$p" >/dev/null 2>&1 || pmb checksum "$p" || die "checksum $p"; done
ok "sommes sha512 des paquets"
[ "$INIT_ONLY" = 1 ] && { ok "pret (--init)"; exit 0; }

# ── the kernel: built once, checked for our modules ────────────────────────
# config-stable.aarch64 is rewritten at every run (same content): the apk is
# matched to it by a stamp (sha512 of the config it was built from), not by
# file dates.
STAMP="$WORK/osmo-rpi4-kernel.config.sha512"
_kapk() { ls -t "$WORK/packages/$PMOS_BRANCH/aarch64"/linux-postmarketos-stable-[0-9]*.apk 2>/dev/null | head -1; }
_kok() { local l; l="$(tar tzf "$1" 2>/dev/null)"; grep -q 'ppp_async\.ko' <<<"$l" && grep -q 'huawei_cdc_ncm\.ko' <<<"$l" \
    && grep -q 'ili9486\.ko' <<<"$l" && grep -q 'ads7846\.ko' <<<"$l" && grep -q 'sctp\.ko' <<<"$l" \
    && grep -q 'rfcomm\.ko' <<<"$l" && grep -q "boot/dtbs/$KDTB" <<<"$l"; }
apk="$(_kapk)"
if [ "$REBUILD" = 0 ] && [ -n "$apk" ] && [ "$(cat "$STAMP" 2>/dev/null)" = "$somme" ] && _kok "$apk"; then
    ok "noyau deja construit sur cette config : $apk"
else
    say "build du noyau aarch64 (croise, long : 1 a 3 h)..."
    pmb -y -j "$JOBS" build --arch aarch64 --force linux-postmarketos-stable \
        || die "build du noyau echoue - $WORK/log.txt"
    apk="$(_kapk)"; [ -n "$apk" ] || die "aucun apk du noyau"
    echo "$somme" > "$STAMP"
fi
_kok "$apk" && ok "noyau : $(basename "$apk") a ppp_async, huawei_cdc_ncm, ili9486, ads7846, sctp et rfcomm" \
    || die "$apk n a pas les modules PPP / E3372h / TFT / SCTP / RFCOMM : la config n a pas ete prise"

say "build des paquets : $OURS"
for p in $OURS; do
    # U-Boot: long under qemu-user, rebuilt only when its APKBUILD changes
    case "$p" in u-boot-*) _f="" ;; *) _f=--force ;; esac
    pmb -y build --arch aarch64 $_f "$p" || die "build de $p echoue - $WORK/log.txt"
done
ok "paquets construits"
# the node: only what is missing or older (pmbootstrap compares with the APKBUILD)
if [ -n "$BANC" ]; then
    say "le noeud GSM du Pi (c54x-noeud-pi) : $(echo $BANC | wc -w) paquets, construits s ils manquent (qosmo : long)"
    for p in $BANC; do
        pmb -y build --arch aarch64 "$p" || die "build de $p echoue - $WORK/log.txt"
    done
    ok "noeud GSM : paquets a jour"
fi
# THE PACKAGES FOR A PI ALREADY RUNNING an older image: rpi4-apks.tar (the last
# build of each of our packages + the public key they are signed with), which
# tools/rpi-install.sh downloads from the release and installs.
_pk="$WORK/packages/$PMOS_BRANCH/aarch64"
_tmp="$(mktemp -d)"
for p in linux-postmarketos-stable device-$DEVICE-nonfree-firmware $OURS \
         $BANC ${BANC:+osmo-stp osmo-hlr-libs osmo-mgw-libs}; do
    f="$(ls -t "$_pk/$p"-[0-9]*.apk 2>/dev/null | head -1)"
    [ -n "$f" ] && cp -f "$f" "$_tmp/"
done
cp -f "$WORK"/config_abuild/*.rsa.pub "$_tmp/" 2>/dev/null
( cd "$_tmp" && sha256sum *.apk *.rsa.pub > SHA256SUMS && tar cf "$OUT/$APKS_TAR" * ) || die "$APKS_TAR"
rm -r "$_tmp"
( cd "$OUT" && sha256sum "$APKS_TAR" > "$APKS_TAR.sha256" )
ok "paquets pour un Pi deja installe : $OUT/$APKS_TAR ($(tar tf "$OUT/$APKS_TAR" | grep -c '\.apk$') apk)"
[ "$INSTALL" = 1 ] || { ok "fini (--no-install)"; exit 0; }

# ── the image ───────────────────────────────────────────────────────────────
say "installation (rootfs + image SD, mot de passe $PASS)..."
pmb -y install --password "$PASS" || die "install echoue - $WORK/log.txt"
IMG="$WORK/chroot_native/home/pmos/rootfs/$DEVICE.img"
[ -f "$IMG" ] || die "image absente : $IMG"
say "compression : $OUT/$IMG_XZ"
rm -f "$OUT/$IMG_XZ"
xz -T0 -6 -c "$IMG" > "$OUT/$IMG_XZ.part" && mv -f "$OUT/$IMG_XZ.part" "$OUT/$IMG_XZ" \
    || die "compression echouee"
( cd "$OUT" && sha256sum "$IMG_XZ" > "$IMG_XZ.sha256" )
ok "image : $OUT/$IMG_XZ ($(du -h "$OUT/$IMG_XZ" | cut -f1)) - $(cut -d' ' -f1 < "$OUT/$IMG_XZ.sha256")"
echo "    xzcat $OUT/$IMG_XZ | sudo dd of=/dev/sdX bs=4M conv=fsync status=progress"
